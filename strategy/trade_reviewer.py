"""交易复盘自动化 — 每笔平仓后自动分类亏损/盈利原因，写入 trade_reviews 表。"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from enum import Enum
from typing import Any

logger = logging.getLogger(__name__)


class LossCategory(str, Enum):
    """亏损分类。"""
    STOP_LOSS = "stop_loss"
    TIMEOUT = "timeout"
    FEE_DRAG = "fee_drag"
    CHASING = "chasing"
    COUNTER_TREND = "counter_trend"
    GAP = "gap"
    PROFIT = "profit"
    BREAKEVEN = "breakeven"
    UNKNOWN = "unknown"


def classify_trade(
    pnl: float,
    reason: str,
    hold_seconds: int,
    entry_score: float | None = None,
    entry_signal_type: str | None = None,
) -> LossCategory:
    """根据交易结果和上下文判定分类。"""
    if pnl >= 0:
        if pnl < 0.5:
            return LossCategory.BREAKEVEN
        return LossCategory.PROFIT

    reason_lower = (reason or "").lower()

    if "sl_hit" in reason_lower or "stop_loss" in reason_lower or "止损" in reason_lower:
        return LossCategory.STOP_LOSS

    if "timeout" in reason_lower or "超时" in reason_lower or hold_seconds > 86400:
        return LossCategory.TIMEOUT

    if abs(pnl) < 2.0 and hold_seconds < 300:
        return LossCategory.FEE_DRAG

    if entry_score is not None and abs(entry_score) > 6.0:
        return LossCategory.CHASING

    if entry_signal_type and "STRONG" in entry_signal_type.upper():
        return LossCategory.COUNTER_TREND

    return LossCategory.UNKNOWN


def review_trade(
    journal_event: dict[str, Any],
    factor_snapshot_id: int | None = None,
    entry_score: float | None = None,
    entry_signal_type: str | None = None,
) -> dict[str, Any] | None:
    """对单笔平仓事件进行复盘分析，返回可写入 trade_reviews 的字典。"""
    event = (journal_event.get("event") or "").strip()
    if event not in ("CLOSE_FULL", "CLOSE_PARTIAL"):
        return None

    pnl = float(journal_event.get("pnl_usdt_est") or 0)
    reason = str(journal_event.get("reason") or "")
    note = str(journal_event.get("note") or "")

    time_utc = journal_event.get("time_utc")
    if isinstance(time_utc, str):
        try:
            time_utc = datetime.fromisoformat(time_utc)
        except (ValueError, TypeError):
            time_utc = datetime.now(timezone.utc)

    hold_seconds = 0
    if "hold" in note.lower():
        try:
            parts = note.lower().split("hold")
            if len(parts) > 1:
                h_str = parts[1].strip().split()[0].replace("s", "").replace(",", "")
                hold_seconds = int(float(h_str))
        except (ValueError, IndexError):
            pass

    category = classify_trade(
        pnl=pnl,
        reason=reason,
        hold_seconds=hold_seconds,
        entry_score=entry_score,
        entry_signal_type=entry_signal_type,
    )

    return {
        "journal_event_id": journal_event.get("id"),
        "ts_utc": time_utc or datetime.now(timezone.utc),
        "symbol": journal_event.get("symbol", ""),
        "strategy": journal_event.get("strategy", ""),
        "side": journal_event.get("side", ""),
        "pnl_usdt": pnl,
        "entry_price": 0.0,
        "exit_price": 0.0,
        "hold_seconds": hold_seconds,
        "loss_category": category.value,
        "entry_factor_snapshot_id": factor_snapshot_id,
        "exit_market_state": None,
        "notes": f"reason={reason}; note={note}",
    }


def persist_review(review_data: dict[str, Any]) -> bool:
    """将复盘数据写入 PG，失败只记日志。"""
    try:
        from web.database import SessionLocal
        from web.models import TradeReview

        with SessionLocal() as db:
            tr = TradeReview(**review_data)
            db.add(tr)
            db.commit()
        return True
    except Exception:
        logger.debug("复盘写入失败（非致命）", exc_info=True)
        return False


def format_daily_report(
    trades: list[dict[str, Any]],
    equity: float | None = None,
    date_str: str | None = None,
) -> str:
    """生成每日策略报告文本（Telegram 推送用）。"""
    if date_str is None:
        date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    total_trades = len(trades)
    wins = sum(1 for t in trades if float(t.get("pnl_usdt_est") or 0) > 0)
    losses = sum(1 for t in trades if float(t.get("pnl_usdt_est") or 0) < 0)
    total_pnl = sum(float(t.get("pnl_usdt_est") or 0) for t in trades)
    win_rate = (wins / (wins + losses) * 100) if (wins + losses) > 0 else 0

    strat_pnl: dict[str, float] = {}
    for t in trades:
        s = t.get("strategy", "unknown")
        strat_pnl[s] = strat_pnl.get(s, 0) + float(t.get("pnl_usdt_est") or 0)

    sym_pnl: dict[str, float] = {}
    for t in trades:
        sym = t.get("symbol", "?")
        sym_pnl[sym] = sym_pnl.get(sym, 0) + float(t.get("pnl_usdt_est") or 0)

    lines = [
        f"📊 每日策略报告 | {date_str} UTC",
        "",
        f"交易数: {total_trades} (胜 {wins} / 负 {losses})",
        f"胜率: {win_rate:.1f}%",
        f"总PnL: {'+' if total_pnl >= 0 else ''}{total_pnl:.2f} USDT",
    ]

    if equity is not None:
        lines.append(f"当前权益: {equity:.2f} USDT")

    if strat_pnl:
        lines.append("")
        lines.append("按策略:")
        for s, p in sorted(strat_pnl.items(), key=lambda x: x[1], reverse=True):
            lines.append(f"  {s}: {'+' if p >= 0 else ''}{p:.2f}")

    if sym_pnl:
        lines.append("")
        lines.append("按品种:")
        top = sorted(sym_pnl.items(), key=lambda x: abs(x[1]), reverse=True)[:5]
        for sym, p in top:
            lines.append(f"  {sym}: {'+' if p >= 0 else ''}{p:.2f}")

    return "\n".join(lines)
