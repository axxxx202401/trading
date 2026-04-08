"""多因子加权打分系统 — 汇总六类因子的得分，生成最终交易信号"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone

from indicators.trend import adx as calc_adx
from indicators.trend import atr_ratio_percentile_rank

from .factors import (
    MarketStructureFactor,
    MomentumFactor,
    SentimentFactor,
    TrendFactor,
    VolatilityFactor,
    VolumeFactor,
)
from .signal import Signal, SignalType

logger = logging.getLogger(__name__)


def _persist_factor_snapshot(
    symbol: str,
    strategy_name: str,
    signal: Signal,
    factors: dict,
    dyn_weights: dict[str, float],
) -> None:
    """后台线程写入因子快照到 PG，失败只记日志不影响交易。"""
    try:
        from web.database import SessionLocal
        from web.models import FactorSnapshot

        snap = FactorSnapshot(
            ts_utc=datetime.now(timezone.utc),
            symbol=symbol,
            strategy=strategy_name,
            signal_type=signal.signal_type.value,
            final_score=signal.score,
            price=signal.price,
            trend_score=factors["trend"].score,
            momentum_score=factors["momentum"].score,
            structure_score=factors["structure"].score,
            sentiment_score=factors["sentiment"].score,
            volume_score=factors["volume"].score,
            volatility_score=factors["volatility"].score,
            weights_json=dyn_weights,
            details_json=signal.details,
        )
        with SessionLocal() as db:
            db.add(snap)
            db.commit()
    except Exception:
        logger.debug("因子快照写入失败（非致命）", exc_info=True)


class MultiFactorScorer:
    """多因子打分系统（6 因子）— 权重与指标参数均可按策略定制。"""

    DEFAULT_WEIGHTS: dict[str, float] = {
        "trend": 0.22,
        "momentum": 0.18,
        "structure": 0.22,
        "sentiment": 0.13,
        "volume": 0.13,
        "volatility": 0.12,
    }

    MAX_SCORES: dict[str, float] = {
        "trend": 4.0,
        "momentum": 2.0,
        "structure": 3.0,
        "sentiment": 3.0,
        "volume": 2.5,
        "volatility": 2.0,
    }

    def __init__(
        self,
        entry_threshold: float = 4.0,
        strong_threshold: float = 6.0,
        strategy_name: str = "",
        persist_snapshots: bool = True,
        factor_weights: dict[str, float] | None = None,
        indicator_params: dict[str, dict] | None = None,
    ):
        self.entry_threshold = entry_threshold
        self.strong_threshold = strong_threshold
        self.strategy_name = strategy_name
        self.persist_snapshots = persist_snapshots

        self.weights = dict(factor_weights) if factor_weights else dict(self.DEFAULT_WEIGHTS)

        ip = indicator_params or {}
        self.trend = TrendFactor(**(ip.get("trend") or {}))
        self.momentum = MomentumFactor(**(ip.get("momentum") or {}))
        self.structure = MarketStructureFactor()
        self.sentiment = SentimentFactor()
        self.volume = VolumeFactor(**(ip.get("volume") or {}))
        self.volatility = VolatilityFactor(**(ip.get("volatility") or {}))

    @staticmethod
    def _dynamic_weights(
        base: dict[str, float],
        adx_val: float | None,
        atr_percentile: float | None,
    ) -> dict[str, float]:
        """根据市况调整因子权重（趋势明确 → 加 trend/momentum；震荡 → 加 structure/volatility）。"""
        w = dict(base)
        if adx_val is not None:
            if adx_val > 30:
                boost = min((adx_val - 30) / 40.0, 0.10)
                w["trend"] += boost
                w["momentum"] += boost * 0.5
                w["structure"] -= boost * 0.5
                w["sentiment"] -= boost * 0.5
                w["volatility"] -= boost * 0.5
            elif adx_val < 18:
                shift = min((18 - adx_val) / 18.0, 0.08)
                w["trend"] -= shift
                w["momentum"] -= shift * 0.5
                w["structure"] += shift * 0.5
                w["volatility"] += shift * 0.5
                w["sentiment"] += shift * 0.5

        if atr_percentile is not None and atr_percentile > 80:
            vol_boost = min((atr_percentile - 80) / 100.0, 0.06)
            w["volatility"] += vol_boost
            w["volume"] -= vol_boost * 0.5
            w["sentiment"] -= vol_boost * 0.5

        total = sum(w.values())
        if total > 0:
            w = {k: v / total for k, v in w.items()}
        return w

    def score(
        self,
        symbol: str,
        closes: list[float],
        highs: list[float],
        lows: list[float],
        volumes: list[float],
        funding_rate: float | None = None,
        long_short_ratio: float | None = None,
        taker_buy_sell_ratio: float | None = None,
        oi_change_pct: float | None = None,
        price_change_pct: float | None = None,
        liquidation_asymmetry: float | None = None,
        fear_greed_index: int | None = None,
        global_ls_ratio: float | None = None,
        top_ls_ratio: float | None = None,
        basis_pct: float | None = None,
        funding_trend: float | None = None,
    ) -> Signal:
        adx_result = calc_adx(highs, lows, closes, 14)
        adx_val = adx_result[0] if adx_result else None
        pct_result = atr_ratio_percentile_rank(highs, lows, closes, 14)
        atr_pct_rank = pct_result[0] if pct_result and pct_result[0] is not None else None

        dyn_weights = self._dynamic_weights(dict(self.weights), adx_val, atr_pct_rank)

        trend_r = self.trend.calculate(closes, highs, lows)
        momentum_r = self.momentum.calculate(closes)
        structure_r = self.structure.calculate(
            taker_buy_sell_ratio=taker_buy_sell_ratio,
            oi_change_pct=oi_change_pct,
            price_change_pct=price_change_pct,
            liquidation_asymmetry=liquidation_asymmetry,
        )
        sentiment_r = self.sentiment.calculate(
            funding_rate=funding_rate,
            long_short_ratio=long_short_ratio,
            fear_greed_index=fear_greed_index,
            global_ls_ratio=global_ls_ratio,
            top_ls_ratio=top_ls_ratio,
            basis_pct=basis_pct,
            funding_trend=funding_trend,
        )
        volume_r = self.volume.calculate(closes, volumes)
        volatility_r = self.volatility.calculate(closes, highs, lows)

        factors = {
            "trend": trend_r,
            "momentum": momentum_r,
            "structure": structure_r,
            "sentiment": sentiment_r,
            "volume": volume_r,
            "volatility": volatility_r,
        }

        weighted_score = 0.0
        total_weight = 0.0

        for name, result in factors.items():
            weight = dyn_weights.get(name, self.weights.get(name, 0))
            max_score = self.MAX_SCORES[name]

            normalized = result.score / max_score if max_score > 0 else 0
            weighted_score += normalized * weight
            total_weight += weight

        final_score = (weighted_score / total_weight) * 8.0 if total_weight > 0 else 0

        entry_th = self.entry_threshold
        strong_th = self.strong_threshold

        if final_score >= strong_th:
            signal_type = SignalType.STRONG_LONG
        elif final_score >= entry_th:
            signal_type = SignalType.LONG
        elif final_score <= -strong_th:
            signal_type = SignalType.STRONG_SHORT
        elif final_score <= -entry_th:
            signal_type = SignalType.SHORT
        else:
            signal_type = SignalType.WAIT

        details = {}
        all_reasons = []
        for name, result in factors.items():
            details[f"{name}_score"] = result.score
            details.update(result.raw_values)
            if result.reason:
                all_reasons.append(f"[{name}] {result.reason}")

        signal = Signal(
            symbol=symbol,
            signal_type=signal_type,
            score=final_score,
            timestamp=time.time(),
            price=closes[-1] if closes else 0,
            details=details,
            reason=" || ".join(all_reasons),
        )

        logger.info(
            "打分完成: %s score=%.2f → %s",
            symbol, final_score, signal_type.value,
        )
        for name, result in factors.items():
            logger.debug(
                "  %s: score=%.2f | %s", name, result.score, result.reason,
            )

        if self.persist_snapshots and self.strategy_name:
            threading.Thread(
                target=_persist_factor_snapshot,
                args=(symbol, self.strategy_name, signal, factors, dyn_weights),
                daemon=True,
            ).start()

        return signal
