"""因子权重在线学习 — 基于 IC 分析的滚动权重优化。

从 factor_snapshots 表读取历史因子得分，
计算各因子与后续 N 根 K 线收益的 rank 相关（IC），
基于滚动 IC 生成新权重，写入 trading_runtime_settings 供热重载。

安全边界：任何因子权重 [5%, 35%]，单次变化不超过 ±5%。
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

logger = logging.getLogger(__name__)

FACTOR_NAMES = ["trend", "momentum", "structure", "sentiment", "volume", "volatility"]

MIN_WEIGHT = 0.05
MAX_WEIGHT = 0.35
MAX_DELTA = 0.05
MIN_SAMPLES_FOR_IC = 30


@dataclass
class FactorLearnerConfig:
    """因子权重学习配置。"""
    enabled: bool = True
    lookback_days: int = 14
    forward_bars: int = 5
    ic_decay: float = 0.95
    run_interval_sec: int = 21600  # 6h
    min_samples: int = 30

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> FactorLearnerConfig:
        """从字典构建。"""
        if not raw:
            return cls()
        kw: dict[str, Any] = {}
        for f in ("enabled", "lookback_days", "forward_bars", "ic_decay",
                   "run_interval_sec", "min_samples"):
            if f in raw:
                kw[f] = raw[f]
        return cls(**kw)


def _rank_correlation(x: list[float], y: list[float]) -> float | None:
    """Spearman rank 相关系数。"""
    n = len(x)
    if n < 3 or len(y) != n:
        return None

    def _ranks(vals: list[float]) -> list[float]:
        indexed = sorted(enumerate(vals), key=lambda p: p[1])
        ranks = [0.0] * n
        for rank_idx, (orig_idx, _) in enumerate(indexed):
            ranks[orig_idx] = float(rank_idx + 1)
        return ranks

    rx = _ranks(x)
    ry = _ranks(y)
    d_sq = sum((a - b) ** 2 for a, b in zip(rx, ry))
    denom = n * (n * n - 1)
    if denom == 0:
        return None
    rho = 1.0 - 6.0 * d_sq / denom
    return rho


def compute_factor_ics(
    snapshots: list[dict[str, Any]],
    prices_after: dict[str, list[float]],
    forward_bars: int = 5,
) -> dict[str, float | None]:
    """计算各因子的 IC（信息系数）。

    snapshots: 按时间排序的因子快照列表
    prices_after: {symbol: [close_t+1, ..., close_t+N]} 匹配快照的后续价格
    """
    factor_scores: dict[str, list[float]] = {f: [] for f in FACTOR_NAMES}
    forward_returns: list[float] = []

    for snap in snapshots:
        symbol = snap.get("symbol", "")
        prices = prices_after.get(f"{symbol}_{snap.get('ts_utc', '')}", [])
        if len(prices) < forward_bars:
            continue

        entry_price = snap.get("price", 0)
        if entry_price <= 0:
            continue

        ret = (prices[forward_bars - 1] - entry_price) / entry_price
        forward_returns.append(ret)

        for f in FACTOR_NAMES:
            score = snap.get(f"{f}_score", 0)
            factor_scores[f].append(float(score))

    ics: dict[str, float | None] = {}
    for f in FACTOR_NAMES:
        scores = factor_scores[f]
        if len(scores) < MIN_SAMPLES_FOR_IC:
            ics[f] = None
            continue
        ics[f] = _rank_correlation(scores, forward_returns)

    return ics


def update_weights_from_ics(
    current_weights: dict[str, float],
    ics: dict[str, float | None],
    ic_decay: float = 0.95,
) -> dict[str, float]:
    """基于 IC 更新权重，应用安全边界。"""
    valid_ics = {f: ic for f, ic in ics.items() if ic is not None and not math.isnan(ic)}

    if len(valid_ics) < 3:
        logger.info("有效 IC 因子数不足 (%d)，保持当前权重", len(valid_ics))
        return dict(current_weights)

    abs_ics = {f: max(abs(ic), 0.01) for f, ic in valid_ics.items()}
    total_abs = sum(abs_ics.values())

    raw_weights: dict[str, float] = {}
    for f in FACTOR_NAMES:
        if f in abs_ics:
            raw_weights[f] = abs_ics[f] / total_abs
        else:
            raw_weights[f] = current_weights.get(f, 1.0 / len(FACTOR_NAMES))

    new_weights: dict[str, float] = {}
    for f in FACTOR_NAMES:
        cur = current_weights.get(f, 1.0 / len(FACTOR_NAMES))
        target = raw_weights[f]
        blended = ic_decay * cur + (1 - ic_decay) * target
        delta = blended - cur
        delta = max(-MAX_DELTA, min(MAX_DELTA, delta))
        w = cur + delta
        w = max(MIN_WEIGHT, min(MAX_WEIGHT, w))
        new_weights[f] = w

    total = sum(new_weights.values())
    if total > 0:
        new_weights = {f: v / total for f, v in new_weights.items()}

    return new_weights


def run_factor_learning(cfg: FactorLearnerConfig) -> dict[str, Any]:
    """执行一次因子权重学习周期。"""
    result: dict[str, Any] = {"updated": False, "ics": {}, "weights": {}, "error": None}

    if not cfg.enabled:
        result["error"] = "disabled"
        return result

    try:
        from sqlalchemy import select

        from web.database import SessionLocal
        from web.models import FactorSnapshot, TradingRuntimeSettings

        cutoff = datetime.now(timezone.utc) - timedelta(days=cfg.lookback_days)

        with SessionLocal() as db:
            stmt = (
                select(FactorSnapshot)
                .where(FactorSnapshot.ts_utc >= cutoff)
                .order_by(FactorSnapshot.ts_utc.asc())
            )
            rows = db.execute(stmt).scalars().all()

            if len(rows) < cfg.min_samples:
                result["error"] = f"样本不足: {len(rows)} < {cfg.min_samples}"
                logger.info("[因子学习] %s", result["error"])
                return result

            snapshots = [
                {
                    "symbol": r.symbol,
                    "ts_utc": r.ts_utc.isoformat() if r.ts_utc else "",
                    "price": r.price,
                    "trend_score": r.trend_score,
                    "momentum_score": r.momentum_score,
                    "structure_score": r.structure_score,
                    "sentiment_score": r.sentiment_score,
                    "volume_score": r.volume_score,
                    "volatility_score": r.volatility_score,
                }
                for r in rows
            ]

            prices_after: dict[str, list[float]] = {}
            for i, snap in enumerate(snapshots):
                key = f"{snap['symbol']}_{snap['ts_utc']}"
                future_prices = []
                for j in range(i + 1, min(i + 1 + cfg.forward_bars, len(snapshots))):
                    if snapshots[j]["symbol"] == snap["symbol"]:
                        future_prices.append(snapshots[j]["price"])
                prices_after[key] = future_prices

            ics = compute_factor_ics(snapshots, prices_after, cfg.forward_bars)
            result["ics"] = {f: round(v, 4) if v is not None else None for f, v in ics.items()}

            settings_row = db.get(TradingRuntimeSettings, "default")
            if settings_row is None:
                result["error"] = "runtime_settings not found"
                return result

            config_data = dict(settings_row.config or {})
            current_weights = config_data.get("factor_weights", {})
            if not current_weights:
                from strategy.scorer import MultiFactorScorer
                current_weights = dict(MultiFactorScorer.WEIGHTS)

            new_weights = update_weights_from_ics(current_weights, ics, cfg.ic_decay)
            result["weights"] = {f: round(v, 4) for f, v in new_weights.items()}

            config_data["factor_weights"] = result["weights"]
            config_data["factor_weights_updated_utc"] = (
                datetime.now(timezone.utc).isoformat()
            )
            config_data["factor_ics"] = result["ics"]

            settings_row.config = config_data
            db.commit()
            result["updated"] = True

            logger.info(
                "[因子学习] 权重已更新: %s (IC: %s)",
                result["weights"],
                result["ics"],
            )

    except Exception as e:
        logger.exception("[因子学习] 执行失败")
        result["error"] = str(e)

    return result
