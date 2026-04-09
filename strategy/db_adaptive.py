"""
根据 PostgreSQL ``trade_journal_events`` 中的平仓流水，在「安全边界」内微调数据库里各合约绑定的
extra_params（覆盖模板），使 entry / 止损宽度 / 盈亏比等随近期表现略作调整；需 strategy_source=database。

启用：PostgreSQL ``trading_runtime_settings.config`` 中 ``db_strategy_adaptive.enabled``。需 ``DATABASE_URL``。

说明：
- 非机器学习「训练」，而是带上下限的规则式反馈；样本过少时不改。
- 仅改 bindings.extra_params，不直接改模板，避免影响其他未交易币种。

详见 docs/TRADE_JOURNAL_DB.md。
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class DbAdaptiveConfig:
    enabled: bool = False
    interval_sec: int = 21_600
    # 已废弃：分析仅读 PostgreSQL；保留字段仅为兼容旧配置结构
    journal_path: str = ""
    min_close_trades: int = 15
    recent_days: float = 30.0
    # 低于该胜率视为「偏亏」，收紧开仓、略放宽止损、降低止盈锚点
    win_rate_floor_pct: float = 42.0
    # 高于该胜率可略放松门槛（小步）
    win_rate_ceiling_pct: float = 55.0
    bump_entry: float = 0.10
    bump_strong: float = 0.12
    widen_sl_atr: float = 0.12
    lower_tp_ratio: float = 0.18
    relax_entry: float = 0.06
    relax_strong: float = 0.08
    tighten_sl_atr: float = 0.06
    raise_tp_ratio: float = 0.10
    # 相对模板基准，extra 侧最多上浮 entry（防无限抬高）
    max_entry_bump_over_template: float = 0.85
    max_sl_mult_over_template: float = 1.2
    min_tp_ratio: float = 1.15
    max_tp_ratio: float = 6.0
    restart_embedded_bot: bool = True
    telegram_on_adjust: bool = False

    @classmethod
    def from_yaml_dict(cls, raw: dict[str, Any] | None) -> DbAdaptiveConfig:
        if not raw:
            return cls()
        kw: dict[str, Any] = {}
        for f in (
            "enabled", "interval_sec", "journal_path", "min_close_trades", "recent_days",
            "win_rate_floor_pct", "win_rate_ceiling_pct",
            "bump_entry", "bump_strong", "widen_sl_atr", "lower_tp_ratio",
            "relax_entry", "relax_strong", "tighten_sl_atr", "raise_tp_ratio",
            "max_entry_bump_over_template", "max_sl_mult_over_template",
            "min_tp_ratio", "max_tp_ratio",
            "restart_embedded_bot", "telegram_on_adjust",
        ):
            if f in raw:
                kw[f] = raw[f]
        return cls(**kw)


def _deep_merge_dict(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    out = dict(a)
    for k, v in b.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge_dict(out[k], v)
        else:
            out[k] = v
    return out


def _per_symbol_close_stats(
    rows: list[dict[str, Any]],
) -> dict[str, tuple[int, int, float]]:
    """symbol -> (wins, losses, total_pnl)"""
    from collections import defaultdict

    agg: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"w": 0, "l": 0, "pnl": 0.0}
    )
    for row in rows:
        ev = (row.get("event") or "").strip()
        if ev not in ("CLOSE_FULL", "CLOSE_PARTIAL"):
            continue
        raw_p = (row.get("pnl_usdt_est") or "").strip()
        if raw_p == "":
            continue
        try:
            pnl = float(raw_p)
        except ValueError:
            continue
        sym = (row.get("symbol") or "").strip().upper()
        if not sym:
            continue
        a = agg[sym]
        a["pnl"] += pnl
        if pnl > 1e-9:
            a["w"] += 1
        elif pnl < -1e-9:
            a["l"] += 1

    out: dict[str, tuple[int, int, float]] = {}
    for k, v in agg.items():
        out[k] = (v["w"], v["l"], v["pnl"])
    return out


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def run_db_adaptive_tick(
    trading_root: str,
    cfg: DbAdaptiveConfig,
    *,
    embedded: bool = False,
) -> dict[str, Any]:
    """
    读流水 → 按 symbol 统计 → 更新各 enabled 绑定的 extra_params → commit。
    embedded=True 且 restart_embedded_bot 时尝试重启 Web 内嵌机器人。
    """
    from web.database import SessionLocal
    from web.models import StrategyTemplate, SymbolStrategyBinding

    summary: dict[str, Any] = {"changes": [], "skipped": [], "errors": []}

    _ = os.path.abspath(trading_root)
    from engine.trade_journal_pg import fetch_journal_rows_for_analytics

    rows = fetch_journal_rows_for_analytics(cfg.recent_days)
    stats = _per_symbol_close_stats(rows)

    try:
        db = SessionLocal()
    except Exception as e:
        summary["errors"].append(f"数据库: {e}")
        return summary

    try:
        bindings = (
            db.query(SymbolStrategyBinding)
            .filter(SymbolStrategyBinding.enabled.is_(True))
            .all()
        )
        for b in bindings:
            sym = str(b.symbol).strip().upper()
            st = stats.get(sym)
            if not st:
                summary["skipped"].append(f"{sym}: 无近期平仓统计")
                continue
            wins, losses, total_pnl = st
            decided = wins + losses
            if decided < cfg.min_close_trades:
                summary["skipped"].append(
                    f"{sym}: 有效平仓 {decided} < {cfg.min_close_trades}",
                )
                continue

            win_rate_pct = 100.0 * wins / decided
            tpl = db.get(StrategyTemplate, int(b.template_id))
            if tpl is None:
                summary["errors"].append(f"{sym}: 模板 {b.template_id} 不存在")
                continue

            base_tpl = dict(tpl.params or {})
            extra = dict(b.extra_params or base_tpl)

            def gv(key: str, fallback: float) -> float:
                v = extra.get(key, fallback)
                try:
                    return float(v)
                except (TypeError, ValueError):
                    return float(fallback)

            tpl_entry = float(base_tpl.get("entry_threshold", 4.5))
            tpl_strong = float(base_tpl.get("strong_threshold", 7.0))
            tpl_sl = float(base_tpl.get("stop_loss_atr_mult", 2.2))
            tpl_tp = float(base_tpl.get("tp_ratio", 2.5))

            entry0 = gv("entry_threshold", tpl_entry)
            strong0 = gv("strong_threshold", tpl_strong)
            sl0 = gv("stop_loss_atr_mult", tpl_sl)
            tp0 = gv("tp_ratio", tpl_tp)

            new_e, new_s, new_sl, new_tp = entry0, strong0, sl0, tp0
            reason = "hold"

            if win_rate_pct < cfg.win_rate_floor_pct or total_pnl < 0:
                new_e = _clamp(
                    entry0 + cfg.bump_entry,
                    tpl_entry,
                    tpl_entry + cfg.max_entry_bump_over_template,
                )
                new_s = _clamp(
                    strong0 + cfg.bump_strong,
                    tpl_strong,
                    tpl_strong + cfg.max_entry_bump_over_template + 0.5,
                )
                new_sl = _clamp(
                    sl0 + cfg.widen_sl_atr,
                    tpl_sl,
                    tpl_sl + cfg.max_sl_mult_over_template,
                )
                new_tp = _clamp(
                    tp0 - cfg.lower_tp_ratio,
                    cfg.min_tp_ratio,
                    cfg.max_tp_ratio,
                )
                reason = "stress_low_win_or_neg_pnl"
            elif win_rate_pct > cfg.win_rate_ceiling_pct and total_pnl > 0:
                new_e = max(tpl_entry - 0.35, entry0 - cfg.relax_entry)
                new_s = max(tpl_strong - 0.45, strong0 - cfg.relax_strong)
                new_sl = _clamp(
                    sl0 - cfg.tighten_sl_atr,
                    max(0.8, tpl_sl * 0.85),
                    tpl_sl + cfg.max_sl_mult_over_template,
                )
                new_tp = _clamp(tp0 + cfg.raise_tp_ratio, cfg.min_tp_ratio, cfg.max_tp_ratio)
                reason = "relax_high_win"

            changed = (
                abs(new_e - entry0) > 1e-6
                or abs(new_s - strong0) > 1e-6
                or abs(new_sl - sl0) > 1e-6
                or abs(new_tp - tp0) > 1e-6
            )
            if not changed:
                summary["skipped"].append(
                    f"{sym}: 已达边界或无变化 win={win_rate_pct:.1f}%",
                )
                continue

            new_extra = dict(extra)
            new_extra["entry_threshold"] = round(new_e, 4)
            new_extra["strong_threshold"] = round(new_s, 4)
            new_extra["stop_loss_atr_mult"] = round(new_sl, 4)
            new_extra["tp_ratio"] = round(new_tp, 4)
            from strategy.param_bounds import clamp_flat_params

            kind = str(tpl.base_kind).strip().lower()
            new_extra, _bound_notes = clamp_flat_params(new_extra, kind)
            if _bound_notes:
                logger.info(
                    "[DB自适应] %s 写库前核心参数夹紧: %s",
                    sym,
                    "; ".join(_bound_notes),
                )
            new_extra["_adaptive_note"] = {
                "updated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "reason": reason,
                "win_rate_pct": round(win_rate_pct, 2),
                "total_pnl": round(total_pnl, 6),
                "closes": decided,
            }

            b.extra_params = new_extra
            summary["changes"].append(
                {
                    "symbol": sym,
                    "win_rate_pct": round(win_rate_pct, 2),
                    "total_pnl": round(total_pnl, 4),
                    "closes": decided,
                    "reason": reason,
                    "before": {
                        "entry_threshold": entry0,
                        "strong_threshold": strong0,
                        "stop_loss_atr_mult": sl0,
                        "tp_ratio": tp0,
                    },
                    "after": {
                        "entry_threshold": new_e,
                        "strong_threshold": new_s,
                        "stop_loss_atr_mult": new_sl,
                        "tp_ratio": new_tp,
                    },
                },
            )
            logger.info(
                "[DB自适应] %s 胜率=%.1f%% PnL≈%.4f → entry %.2f→%.2f sl×%.2f→%.2f tp×%.2f→%.2f (%s)",
                sym,
                win_rate_pct,
                total_pnl,
                entry0,
                new_e,
                sl0,
                new_sl,
                tp0,
                new_tp,
                reason,
            )

        if summary["changes"]:
            db.commit()
        else:
            db.rollback()

    except Exception as e:
        logger.exception("[DB自适应] 执行失败")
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

    if summary["changes"] and cfg.restart_embedded_bot and embedded:
        _schedule_deferred_restart(summary)

    if summary["changes"] and not embedded:
        summary["standalone_hint"] = (
            "已写入 PostgreSQL；独立 main.py 进程请重启，或在多策略主循环内将经 profile_hot_reload_sec / "
            "DB 写入触发的热重载拉取最新 extra_params。"
        )

    return summary


def _schedule_deferred_restart(summary: dict[str, Any]) -> None:
    """在独立线程延迟重启，避免从机器人线程内部 join 自身。"""
    import threading

    def _do_restart() -> None:
        try:
            from web.services import trading_bot_service

            r = trading_bot_service.restart_bot()
            summary["restart"] = r
            logger.info("[DB自适应] 延迟重启内嵌机器人完成: %s", r)
        except Exception as e:
            summary["restart_error"] = str(e)
            logger.warning("[DB自适应] 延迟重启内嵌机器人失败: %s", e)

    t = threading.Timer(3.0, _do_restart)
    t.daemon = True
    t.start()
    logger.info("[DB自适应] 已调度 3 秒后延迟重启内嵌机器人")


def format_db_adaptive_telegram(summary: dict[str, Any]) -> str:
    ch = summary.get("changes") or []
    if not ch:
        return ""
    lines = ["📉 数据库策略自适应 · 已调整合约覆盖参数", ""]
    for c in ch:
        lines.append(
            f"• {c['symbol']}: 胜率 {c['win_rate_pct']:.1f}% | "
            f"平仓 {c['closes']} | PnL≈{c['total_pnl']:.2f} U",
        )
        a = c.get("after") or {}
        lines.append(
            f"  entry {a.get('entry_threshold')} | "
            f"SL×{a.get('stop_loss_atr_mult')} | tp×{a.get('tp_ratio')}",
        )
        lines.append("")
    return "\n".join(lines).strip()[:4090]
