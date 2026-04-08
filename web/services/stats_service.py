"""基于 PG trade_journal_events 的统计。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from web.models import TradeJournalEvent


def _parse_pnl(s: str | None) -> float:
    if not s or not str(s).strip():
        return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def overview_stats(session: Session, days: int = 45) -> dict[str, Any]:
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    q = select(TradeJournalEvent).where(
        TradeJournalEvent.time_utc >= cutoff,
        TradeJournalEvent.event.in_(["CLOSE_FULL", "CLOSE_PARTIAL"]),
    )
    rows = session.execute(q).scalars().all()
    by_strat: dict[str, dict[str, Any]] = {}
    for r in rows:
        st = r.strategy
        if st not in by_strat:
            by_strat[st] = {"closes": 0, "wins": 0, "losses": 0, "pnl": 0.0}
        pnl = _parse_pnl(r.pnl_usdt_est)
        s = by_strat[st]
        s["closes"] += 1
        s["pnl"] += pnl
        if pnl > 1e-9:
            s["wins"] += 1
        elif pnl < -1e-9:
            s["losses"] += 1

    out = []
    for name, v in sorted(by_strat.items()):
        d = v["wins"] + v["losses"]
        wr = (100.0 * v["wins"] / d) if d else None
        out.append(
            {
                "strategy": name,
                "closes": v["closes"],
                "wins": v["wins"],
                "losses": v["losses"],
                "win_rate_pct": round(wr, 2) if wr is not None else None,
                "total_pnl": round(v["pnl"], 4),
            }
        )
    hint_if_empty = ""
    if not rows:
        hint_if_empty = (
            "该时间窗口内无平仓记录：若实盘有交易，请确认机器人已写 PostgreSQL（trade_journal_events），"
            "DATABASE_URL 正确；历史仅 CSV 时可 POST /api/v1/sync/journal 补录。详见 docs/TRADE_JOURNAL_DB.md。"
        )
    return {
        "strategies": out,
        "days": days,
        "cutoff_utc": cutoff.isoformat(),
        "as_of_utc": datetime.now(timezone.utc).isoformat(),
        "close_events_in_window": len(rows),
        "hint_if_empty": hint_if_empty or None,
    }


def reason_breakdown(session: Session, days: int = 45) -> list[dict[str, Any]]:
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    rows = session.execute(
        select(TradeJournalEvent).where(
            TradeJournalEvent.time_utc >= cutoff,
            TradeJournalEvent.event.in_(["CLOSE_FULL", "CLOSE_PARTIAL"]),
        )
    ).scalars().all()
    bucket: dict[str, dict[str, Any]] = {}
    for r in rows:
        key = (r.reason or "").strip() or "(空)"
        if key not in bucket:
            bucket[key] = {"reason": key, "count": 0, "total_pnl": 0.0}
        bucket[key]["count"] += 1
        bucket[key]["total_pnl"] += _parse_pnl(r.pnl_usdt_est)
    return sorted(
        [
            {"reason": k, "count": v["count"], "total_pnl": round(v["total_pnl"], 4)}
            for k, v in bucket.items()
        ],
        key=lambda x: x["total_pnl"],
    )


def symbol_breakdown(session: Session, days: int = 45) -> list[dict[str, Any]]:
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    rows = session.execute(
        select(TradeJournalEvent).where(
            TradeJournalEvent.time_utc >= cutoff,
            TradeJournalEvent.event.in_(["CLOSE_FULL", "CLOSE_PARTIAL"]),
        )
    ).scalars().all()
    bucket: dict[str, dict[str, Any]] = {}
    for r in rows:
        sym = r.symbol
        if sym not in bucket:
            bucket[sym] = {"symbol": sym, "closes": 0, "total_pnl": 0.0, "wins": 0, "losses": 0}
        pnl = _parse_pnl(r.pnl_usdt_est)
        b = bucket[sym]
        b["closes"] += 1
        b["total_pnl"] += pnl
        if pnl > 1e-9:
            b["wins"] += 1
        elif pnl < -1e-9:
            b["losses"] += 1
    return sorted(
        [{**v, "total_pnl": round(v["total_pnl"], 4)} for v in bucket.values()],
        key=lambda x: abs(x["total_pnl"]),
        reverse=True,
    )


def pnl_window_stats(session: Session, days: int = 7) -> dict[str, Any]:
    """
    滚动「最近 N 天」UTC 内平仓事件的盈亏汇总（与 overview 同源，专为「一周亏损」等问答与 API 提供）。
    """
    days = max(1, min(int(days), 365))
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    rows = list(
        session.execute(
            select(TradeJournalEvent).where(
                TradeJournalEvent.time_utc >= cutoff,
                TradeJournalEvent.event.in_(["CLOSE_FULL", "CLOSE_PARTIAL"]),
            )
        )
        .scalars()
        .all()
    )
    total = 0.0
    sum_win = 0.0
    sum_loss = 0.0
    wins = 0
    losses = 0
    by_strat: dict[str, dict[str, Any]] = {}
    for r in rows:
        pnl = _parse_pnl(r.pnl_usdt_est)
        total += pnl
        st = (r.strategy or "").strip() or "?"
        if st not in by_strat:
            by_strat[st] = {"closes": 0, "wins": 0, "losses": 0, "pnl": 0.0}
        s = by_strat[st]
        s["closes"] += 1
        s["pnl"] += pnl
        if pnl > 1e-9:
            sum_win += pnl
            wins += 1
            s["wins"] += 1
        elif pnl < -1e-9:
            sum_loss += pnl
            losses += 1
            s["losses"] += 1

    strategies: list[dict[str, Any]] = []
    for name, v in sorted(by_strat.items()):
        d = v["wins"] + v["losses"]
        wr = (100.0 * v["wins"] / d) if d else None
        strategies.append(
            {
                "strategy": name,
                "closes": v["closes"],
                "wins": v["wins"],
                "losses": v["losses"],
                "win_rate_pct": round(wr, 2) if wr is not None else None,
                "total_pnl": round(v["pnl"], 4),
            }
        )

    hint = ""
    if not rows:
        hint = (
            "该窗口内无平仓记录：若实盘有交易，请确认机器人已写 PostgreSQL（trade_journal_events），"
            "DATABASE_URL 正确；历史仅 CSV 时可 POST /api/v1/sync/journal 补录。详见 docs/TRADE_JOURNAL_DB.md。"
        )

    return {
        "days": days,
        "cutoff_utc": cutoff.isoformat(),
        "as_of_utc": datetime.now(timezone.utc).isoformat(),
        "close_trades": len(rows),
        "wins": wins,
        "losses": losses,
        "total_realized_pnl_usdt": round(total, 4),
        "sum_winning_pnl_usdt": round(sum_win, 4),
        "sum_losing_pnl_usdt": round(sum_loss, 4),
        "strategies": strategies,
        "hint_if_empty": hint or None,
    }
