from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from web.deps import get_db_session, require_token
from web.models import TradeJournalEvent
from web.services import binance_service
from web.services.dashboard_insight import build_dashboard_insight
from web.settings import get_settings

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


@router.get("/summary")
def summary(
    include_insight: bool = Query(
        False,
        description="为 true 时在响应中附带 insight（PG 盈亏、成长状态、行情快照 tail），减少首屏请求次数",
    ),
    _: str = Depends(require_token),
    db: Session = Depends(get_db_session),
):
    s = get_settings()
    root = s.trading_root
    err = None
    testnet = True
    bal = None
    active = []
    try:
        client = binance_service.get_trading_client(root)
        testnet = bool(getattr(client.config, "testnet", True))
        bal = client.get_usdt_balance()
        positions = client.get_positions()
        active = [p for p in positions if abs(float(p.get("positionAmt", 0) or 0)) > 0]
    except Exception as e:
        err = str(e)

    n_journal = db.execute(select(func.count()).select_from(TradeJournalEvent)).scalar() or 0

    out: dict = {
        "usdt_balance": bal,
        "positions": active[:50],
        "position_count": len(active),
        "journal_rows_in_db": int(n_journal),
        "testnet": testnet,
        "error": err,
    }
    if include_insight:
        out["insight"] = build_dashboard_insight(db, root)
    return out


@router.get("/insight")
def trading_insight(
    _: str = Depends(require_token),
    db: Session = Depends(get_db_session),
):
    """
    聚合：近 7/30 天已实现盈亏、策略成长状态文件摘要、最近平仓、自适应开关（YAML+DB 合并后）。
    """
    s = get_settings()
    return build_dashboard_insight(db, s.trading_root)
