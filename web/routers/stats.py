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
from web.services.trade_review_stats import trade_review_window_stats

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


@router.get("/trade-reviews")
def trade_reviews(
    _: str = Depends(require_token),
    db: Session = Depends(get_db_session),
    hours: int = Query(24, ge=1, le=8760, description="统计最近若干小时（UTC）内的 trade_reviews"),
    strategy_prefix: str = Query(
        "turbo",
        min_length=1,
        max_length=32,
        description="策略名前缀匹配，如 turbo 对应各 turbo:合约",
    ),
    symbol: str | None = Query(
        None,
        max_length=32,
        description="可选：仅该合约（如 ETHUSDT）",
    ),
):
    """复盘表聚合：胜率、均盈亏、最大连续亏损、loss_category / notes 分布（数据源：trading_web.trade_reviews）。"""
    return trade_review_window_stats(db, hours, strategy_prefix, symbol)
