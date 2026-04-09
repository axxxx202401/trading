"""
根据主周期 K 线的 ATR% 分位与 ADX，将「波动/趋势分桶」写入各合约 ``extra_params``，
与 ``db_adaptive``（流水反馈）互补：前者偏**行情结构**，后者偏**近期盈亏**。

- 仅在 **分桶变化** 时更新数据库，避免每个周期刷写。
- 与运行时 ``dynamic_tp`` / 补仓动态参数：**库内为锚点**，盘中仍在锚点上乘行情微调。

启用：``trading_runtime_settings.config.market_regime_adaptive.enabled`` 或
``binance/config.yaml`` 顶层 ``market_regime_adaptive.enabled``（DB 覆盖 YAML）。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class MarketRegimeAdaptiveConfig:
    enabled: bool = False
    interval_sec: int = 3600
    # ATR% 在窗口内分位：高于 high → high_vol；低于 low → low_vol；否则 mid
    atr_pctile_high: float = 72.0
    atr_pctile_low: float = 28.0
    # ADX 高于该值视为趋势偏强，补仓触发略收紧（避免强趋势逆势补）
    adx_trending_min: float = 26.0
    # 相对模板锚点的小幅调整（夹在安全边界内）
    high_vol_sl_mult: float = 1.06
    high_vol_tp_mult: float = 0.97
    high_vol_avg_trig_add: float = 0.06
    low_vol_sl_mult: float = 0.96
    low_vol_tp_mult: float = 1.03
    low_vol_avg_trig_add: float = -0.05
    min_tp_ratio: float = 1.12
    max_tp_ratio: float = 6.0
    min_sl_mult: float = 1.35
    max_sl_mult: float = 4.2
    # 写库后是否发 Telegram（与 db_strategy_adaptive.telegram_on_adjust 类似）
    telegram_on_adjust: bool = False

    @classmethod
    def from_yaml_dict(cls, raw: dict[str, Any] | None) -> MarketRegimeAdaptiveConfig:
        if not raw:
            return cls()
        kw: dict[str, Any] = {}
        for f in (
            "enabled",
            "interval_sec",
            "atr_pctile_high",
            "atr_pctile_low",
            "adx_trending_min",
            "high_vol_sl_mult",
            "high_vol_tp_mult",
            "high_vol_avg_trig_add",
            "low_vol_sl_mult",
            "low_vol_tp_mult",
            "low_vol_avg_trig_add",
            "min_tp_ratio",
            "max_tp_ratio",
            "min_sl_mult",
            "max_sl_mult",
            "telegram_on_adjust",
        ):
            if f in raw:
                kw[f] = raw[f]
        return cls(**kw)


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def _classify_bucket(
    atr_pct: float | None, cfg: MarketRegimeAdaptiveConfig
) -> str | None:
    if atr_pct is None:
        return None
    if atr_pct >= cfg.atr_pctile_high:
        return "high_vol"
    if atr_pct <= cfg.atr_pctile_low:
        return "low_vol"
    return "mid"


def run_market_regime_adaptive_tick(
    cfg: MarketRegimeAdaptiveConfig,
    *,
    get_buffer: Any,
    get_profiles_by_symbol: dict[str, Any],
) -> dict[str, Any]:
    """
    get_buffer(symbol, interval) -> buffer | None
    get_profiles_by_symbol: symbol -> TradingProfile（含 main_interval 等）
    """
    summary: dict[str, Any] = {"changes": [], "skipped": [], "errors": []}
    if not cfg.enabled:
        summary["skipped"].append("disabled")
        return summary

    from indicators.trend import adx, atr_ratio_percentile_rank
    from web.database import SessionLocal
    from web.models import StrategyTemplate, SymbolStrategyBinding

    try:
        db = SessionLocal()
    except Exception as e:
        summary["errors"].append(str(e))
        return summary

    try:
        bindings = (
            db.query(SymbolStrategyBinding)
            .filter(SymbolStrategyBinding.enabled.is_(True))
            .all()
        )
        for b in bindings:
            sym = str(b.symbol).strip().upper()
            prof = get_profiles_by_symbol.get(sym)
            if prof is None:
                summary["skipped"].append(f"{sym}: 无运行中策略实例")
                continue
            main_iv = prof.main_interval
            buf = get_buffer(sym, main_iv)
            if buf is None or buf.size < 50:
                summary["skipped"].append(f"{sym}: K 线不足")
                continue
            atr_pct, _atr_r = atr_ratio_percentile_rank(
                buf.highs, buf.lows, buf.closes, 14
            )
            adx_r = adx(buf.highs, buf.lows, buf.closes, 14)
            adx_val = float(adx_r[0]) if adx_r else None
            bucket = _classify_bucket(atr_pct, cfg)
            if bucket is None:
                summary["skipped"].append(f"{sym}: ATR 分位不可用")
                continue

            tpl = db.get(StrategyTemplate, int(b.template_id))
            if tpl is None:
                summary["errors"].append(f"{sym}: 模板缺失")
                continue

            base_tpl = dict(tpl.params or {})
            extra = dict(b.extra_params or {})
            prev_note = extra.get("_market_regime_note") or {}
            prev_bucket = str(prev_note.get("bucket") or "")

            if prev_bucket == bucket:
                summary["skipped"].append(f"{sym}: 分桶未变 ({bucket})")
                continue

            def gv(key: str, fb: float) -> float:
                m = {**base_tpl, **extra}
                try:
                    return float(m.get(key, fb))
                except (TypeError, ValueError):
                    return float(fb)

            tpl_sl = float(base_tpl.get("stop_loss_atr_mult", 2.4))
            tpl_tp = float(base_tpl.get("tp_ratio", 2.1))
            tpl_avg = float(base_tpl.get("averaging_trigger_atr_mult", 0.75))

            sl0 = gv("stop_loss_atr_mult", tpl_sl)
            tp0 = gv("tp_ratio", tpl_tp)
            avg0 = gv("averaging_trigger_atr_mult", tpl_avg)

            new_sl, new_tp, new_avg = sl0, tp0, avg0
            if bucket == "high_vol":
                new_sl = _clamp(sl0 * cfg.high_vol_sl_mult, cfg.min_sl_mult, cfg.max_sl_mult)
                new_tp = _clamp(tp0 * cfg.high_vol_tp_mult, cfg.min_tp_ratio, cfg.max_tp_ratio)
                new_avg = _clamp(avg0 + cfg.high_vol_avg_trig_add, 0.42, 1.35)
            elif bucket == "low_vol":
                new_sl = _clamp(sl0 * cfg.low_vol_sl_mult, cfg.min_sl_mult, cfg.max_sl_mult)
                new_tp = _clamp(tp0 * cfg.low_vol_tp_mult, cfg.min_tp_ratio, cfg.max_tp_ratio)
                new_avg = _clamp(avg0 + cfg.low_vol_avg_trig_add, 0.42, 1.35)
            else:
                # mid：向模板锚点温和回摆（保留 db_adaptive 等其它来源的大致水平）
                new_sl = _clamp(sl0 * 0.55 + tpl_sl * 0.45, cfg.min_sl_mult, cfg.max_sl_mult)
                new_tp = _clamp(tp0 * 0.55 + tpl_tp * 0.45, cfg.min_tp_ratio, cfg.max_tp_ratio)
                new_avg = _clamp(avg0 * 0.55 + tpl_avg * 0.45, 0.42, 1.35)

            if adx_val is not None and adx_val >= cfg.adx_trending_min and bucket == "high_vol":
                new_avg = _clamp(new_avg + 0.04, 0.42, 1.35)

            new_extra = dict(extra)
            new_extra["stop_loss_atr_mult"] = round(new_sl, 4)
            new_extra["tp_ratio"] = round(new_tp, 4)
            new_extra["averaging_trigger_atr_mult"] = round(new_avg, 4)
            from strategy.param_bounds import clamp_flat_params

            kind = str(tpl.base_kind).strip().lower()
            new_extra, _mr_notes = clamp_flat_params(new_extra, kind)
            if _mr_notes:
                logger.info(
                    "[行情分桶] %s 写库前核心参数夹紧: %s",
                    sym,
                    "; ".join(_mr_notes),
                )
            new_extra["_market_regime_note"] = {
                "bucket": bucket,
                "prev_bucket": prev_bucket or None,
                "atr_pctile": atr_pct,
                "adx": round(adx_val, 2) if adx_val is not None else None,
                "updated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }

            b.extra_params = new_extra
            summary["changes"].append(
                {
                    "symbol": sym,
                    "prev_bucket": prev_bucket or "",
                    "bucket": bucket,
                    "atr_pctile": atr_pct,
                    "adx": adx_val,
                    "after": {
                        "stop_loss_atr_mult": new_sl,
                        "tp_ratio": new_tp,
                        "averaging_trigger_atr_mult": new_avg,
                    },
                },
            )
            logger.info(
                "[行情分桶] %s %s→%s ATR分位≈%.1f ADX≈%s → SL×%.3f tp×%.3f 补仓触发×%.3f",
                sym,
                prev_bucket or "-",
                bucket,
                atr_pct if atr_pct is not None else -1,
                f"{adx_val:.1f}" if adx_val is not None else "-",
                new_sl,
                new_tp,
                new_avg,
            )

        if summary["changes"]:
            db.commit()
        else:
            db.rollback()
    except Exception as e:
        logger.exception("[行情分桶] 失败")
        summary["errors"].append(str(e))
        try:
            db.rollback()
        except Exception:
            pass
    finally:
        try:
            db.close()
        except Exception:
            pass

    return summary


def format_market_regime_telegram(summary: dict[str, Any]) -> str:
    ch = summary.get("changes") or []
    if not ch:
        return ""
    lines: list[str] = ["📊 行情分桶 · 已更新合约 extra_params 锚点", ""]
    for c in ch:
        sym = c.get("symbol", "?")
        prev_b = c.get("prev_bucket") or "-"
        b = c.get("bucket", "?")
        ap = c.get("atr_pctile")
        adx = c.get("adx")
        a = c.get("after") or {}
        lines.append(f"• {sym}: {prev_b} → {b} | ATR分位≈{ap} ADX≈{adx}")
        lines.append(
            f"  SL×{a.get('stop_loss_atr_mult')} | tp×{a.get('tp_ratio')} | "
            f"补仓触发×{a.get('averaging_trigger_atr_mult')}",
        )
        lines.append("")
    return "\n".join(lines).strip()[:4090]
