"""权益曲线 API — 从 equity_snapshots 表读取历史数据，供前端图表展示。"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from web.deps import get_db_session, require_token
from web.models import EquitySnapshot, TradeJournalEvent

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/stats", tags=["stats"])


@router.get("/equity-curve")
def equity_curve(
    days: int = Query(default=30, ge=1, le=365),
    _: str = Depends(require_token),
    db: Session = Depends(get_db_session),
) -> dict[str, Any]:
    """返回权益曲线数据点（时间 + 权益 + 余额 + 浮动盈亏）。"""
    from datetime import timedelta

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    stmt = (
        select(EquitySnapshot)
        .where(EquitySnapshot.ts_utc >= cutoff)
        .order_by(EquitySnapshot.ts_utc.asc())
    )
    rows = db.execute(stmt).scalars().all()

    points = [
        {
            "ts": r.ts_utc.isoformat(),
            "equity": r.equity,
            "wallet_balance": r.wallet_balance,
            "unrealized_pnl": r.unrealized_pnl,
            "open_positions": r.open_positions,
        }
        for r in rows
    ]
    return {"days": days, "count": len(points), "data": points}


@router.get("/key-metrics")
def key_metrics(
    days: int = Query(default=30, ge=1, le=365),
    _: str = Depends(require_token),
    db: Session = Depends(get_db_session),
) -> dict[str, Any]:
    """关键绩效指标：胜率/盈亏比/最大回撤/交易数。"""
    from datetime import timedelta

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    stmt = (
        select(TradeJournalEvent)
        .where(
            TradeJournalEvent.time_utc >= cutoff,
            TradeJournalEvent.event.in_(["CLOSE_FULL", "CLOSE_PARTIAL"]),
        )
    )
    rows = db.execute(stmt).scalars().all()

    wins = 0
    losses = 0
    total_profit = 0.0
    total_loss = 0.0
    total_pnl = 0.0

    for r in rows:
        pnl = float(r.pnl_usdt_est or 0)
        total_pnl += pnl
        if pnl > 0:
            wins += 1
            total_profit += pnl
        elif pnl < 0:
            losses += 1
            total_loss += abs(pnl)

    decided = wins + losses
    win_rate = (wins / decided * 100) if decided > 0 else 0
    profit_factor = (total_profit / total_loss) if total_loss > 0 else float("inf")
    avg_win = (total_profit / wins) if wins > 0 else 0
    avg_loss = (total_loss / losses) if losses > 0 else 0

    eq_stmt = (
        select(EquitySnapshot.equity)
        .where(EquitySnapshot.ts_utc >= cutoff)
        .order_by(EquitySnapshot.ts_utc.asc())
    )
    eq_rows = [r for r in db.execute(eq_stmt).scalars().all()]

    max_drawdown_pct = 0.0
    if eq_rows:
        peak = eq_rows[0]
        for eq in eq_rows:
            if eq > peak:
                peak = eq
            dd = (peak - eq) / peak * 100 if peak > 0 else 0
            if dd > max_drawdown_pct:
                max_drawdown_pct = dd

    return {
        "days": days,
        "total_trades": decided,
        "wins": wins,
        "losses": losses,
        "win_rate_pct": round(win_rate, 2),
        "profit_factor": round(profit_factor, 4) if profit_factor != float("inf") else None,
        "avg_win": round(avg_win, 4),
        "avg_loss": round(avg_loss, 4),
        "total_pnl": round(total_pnl, 4),
        "max_drawdown_pct": round(max_drawdown_pct, 2),
    }
