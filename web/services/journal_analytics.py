"""交易流水查询与汇总（PostgreSQL trade_journal_events）。"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from web.models import TradeJournalEvent


def _parse_pnl(s: str | None) -> float | None:
    if not s or not str(s).strip():
        return None
    try:
        return float(s)
    except ValueError:
        return None


def apply_journal_filters(
    stmt: Any,
    *,
    strategy: str | None = None,
    symbol: str | None = None,
    events: list[str] | None = None,
    from_utc: datetime | None = None,
    to_utc: datetime | None = None,
) -> Any:
    """
    策略筛选：不含 ``:`` 时按前缀匹配（如 ``turbo`` → 各 ``turbo:<合约>``）；
    含 ``:`` 时精确匹配策略键。
    """
    if strategy and str(strategy).strip():
        s = str(strategy).strip()
        if ":" in s:
            stmt = stmt.where(TradeJournalEvent.strategy == s)
        else:
            stmt = stmt.where(TradeJournalEvent.strategy.like(f"{s}%"))
    if symbol and str(symbol).strip():
        stmt = stmt.where(TradeJournalEvent.symbol == str(symbol).strip().upper())
    if events:
        stmt = stmt.where(TradeJournalEvent.event.in_(events))
    if from_utc is not None:
        stmt = stmt.where(TradeJournalEvent.time_utc >= from_utc)
    if to_utc is not None:
        stmt = stmt.where(TradeJournalEvent.time_utc <= to_utc)
    return stmt


def summarize_close_events(
    session: Session,
    *,
    strategy: str | None = None,
    symbol: str | None = None,
    from_utc: datetime | None = None,
    to_utc: datetime | None = None,
    max_rows: int = 20000,
) -> dict[str, Any]:
    """
    对时间窗内平仓事件（CLOSE_FULL / CLOSE_PARTIAL）做盈亏与原因分布汇总。
    未指定 from_utc 时默认最近 30 天（UTC）。
    """
    now = datetime.now(timezone.utc)
    default_window_applied = False
    if from_utc is None and to_utc is None:
        from_utc = now - timedelta(days=30)
        to_utc = now
        default_window_applied = True
    elif from_utc is None and to_utc is not None:
        from_utc = to_utc - timedelta(days=30)
    elif from_utc is not None and to_utc is None:
        to_utc = now

    q = select(TradeJournalEvent).where(
        TradeJournalEvent.event.in_(["CLOSE_FULL", "CLOSE_PARTIAL"]),
    )
    q = apply_journal_filters(
        q,
        strategy=strategy,
        symbol=symbol,
        events=None,
        from_utc=from_utc,
        to_utc=to_utc,
    )
    q = q.order_by(TradeJournalEvent.time_utc.desc()).limit(max_rows + 1)
    rows = list(session.execute(q).scalars().all())

    truncated = len(rows) > max_rows
    if truncated:
        rows = rows[:max_rows]

    wins = losses = be = 0
    total = 0.0
    reasons: Counter[str] = Counter()
    for r in rows:
        pnl = _parse_pnl(r.pnl_usdt_est)
        if pnl is None:
            continue
        total += pnl
        rs = (r.reason or "").strip() or "(空)"
        if len(rs) > 120:
            rs = rs[:117] + "…"
        reasons[rs] += 1
        if pnl > 1e-9:
            wins += 1
        elif pnl < -1e-9:
            losses += 1
        else:
            be += 1

    decided = wins + losses
    wr = (100.0 * wins / decided) if decided else None

    reason_top = [
        {"reason": k, "count": c}
        for k, c in reasons.most_common(12)
    ]

    return {
        "as_of_utc": now.isoformat(),
        "default_window_applied": default_window_applied,
        "window": {
            "from_utc": from_utc.isoformat() if from_utc else None,
            "to_utc": to_utc.isoformat() if to_utc else None,
        },
        "close_trades": len(rows),
        "wins": wins,
        "losses": losses,
        "breakeven": be,
        "win_rate_pct": round(wr, 2) if wr is not None else None,
        "total_pnl_usdt": round(total, 4),
        "reason_top": reason_top,
        "truncated": truncated,
        "hint_if_truncated": (
            f"平仓条数超过 {max_rows}，汇总仅基于前 {max_rows} 条；请缩短时间范围。"
            if truncated
            else None
        ),
    }
