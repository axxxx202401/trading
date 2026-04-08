from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from web.deps import get_db_session, require_token
from web.models import TradeJournalEvent

router = APIRouter(prefix="/journal", tags=["journal"])


@router.get("/close-markers")
def close_markers_for_chart(
    _: str = Depends(require_token),
    db: Session = Depends(get_db_session),
    symbol: str = Query(..., min_length=3, max_length=32, description="合约如 BTCUSDT"),
    limit: int = Query(80, ge=1, le=300),
):
    """
    仅平仓事件，供 K 线页标注（时间对齐到 K 线柱，不含成交价）。
    """
    sym = symbol.strip().upper()
    q = (
        select(TradeJournalEvent)
        .where(
            TradeJournalEvent.symbol == sym,
            TradeJournalEvent.event.in_(["CLOSE_FULL", "CLOSE_PARTIAL"]),
        )
        .order_by(TradeJournalEvent.time_utc.desc())
        .limit(limit)
    )
    rows = list(db.execute(q).scalars().all())
    markers: list[dict] = []
    for r in reversed(rows):
        ts = r.time_utc.timestamp()
        pnl = (r.pnl_usdt_est or "").strip()
        label = f"{r.strategy}" + (f" {pnl}" if pnl else "")
        markers.append(
            {
                "time_utc": r.time_utc.isoformat(),
                "time": int(ts),
                "strategy": r.strategy,
                "pnl_usdt_est": r.pnl_usdt_est,
                "reason": (r.reason or "")[:80],
                "label": label[:48],
            }
        )
    return {"symbol": sym, "count": len(markers), "markers": markers}


@router.get("")
def list_journal(
    _: str = Depends(require_token),
    db: Session = Depends(get_db_session),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    strategy: str | None = None,
    symbol: str | None = None,
):
    fq = select(func.count()).select_from(TradeJournalEvent)
    if strategy:
        fq = fq.where(TradeJournalEvent.strategy == strategy)
    if symbol:
        fq = fq.where(TradeJournalEvent.symbol == symbol)
    total = db.execute(fq).scalar() or 0

    q = select(TradeJournalEvent).order_by(TradeJournalEvent.time_utc.desc())
    if strategy:
        q = q.where(TradeJournalEvent.strategy == strategy)
    if symbol:
        q = q.where(TradeJournalEvent.symbol == symbol)
    q = q.offset((page - 1) * page_size).limit(page_size)
    rows = db.execute(q).scalars().all()
    items = []
    for r in rows:
        items.append(
            {
                "id": r.id,
                "time_utc": r.time_utc.isoformat(),
                "strategy": r.strategy,
                "symbol": r.symbol,
                "side": r.side,
                "event": r.event,
                "qty": r.qty,
                "pnl_usdt_est": r.pnl_usdt_est,
                "reason": r.reason,
                "note": r.note,
            }
        )
    return {"total": total, "page": page, "page_size": page_size, "items": items}
