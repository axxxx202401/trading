from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from web.deps import get_db_session, require_token
from web.services.stats_service import (
    overview_stats,
    pnl_window_stats,
    reason_breakdown,
    symbol_breakdown,
)

router = APIRouter(prefix="/stats", tags=["stats"])


@router.get("/overview")
def overview(
    _: str = Depends(require_token),
    db: Session = Depends(get_db_session),
    days: int = Query(45, ge=1, le=365),
):
    return overview_stats(db, days)


@router.get("/pnl-window")
def pnl_window(
    _: str = Depends(require_token),
    db: Session = Depends(get_db_session),
    days: int = Query(7, ge=1, le=365, description="统计最近 N 天（UTC）内平仓盈亏"),
):
    """最近 N 天已实现盈亏汇总；适合「一周内亏损」等查询。数据来自 PG trade_journal_events（需先同步 CSV）。"""
    return pnl_window_stats(db, days)


@router.get("/reasons")
def reasons(
    _: str = Depends(require_token),
    db: Session = Depends(get_db_session),
    days: int = Query(45, ge=1, le=365),
):
    return {"items": reason_breakdown(db, days), "days": days}


@router.get("/symbols")
def symbols(
    _: str = Depends(require_token),
    db: Session = Depends(get_db_session),
    days: int = Query(45, ge=1, le=365),
):
    return {"items": symbol_breakdown(db, days), "days": days}
