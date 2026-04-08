from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from web.deps import get_db_session, require_token
from web.models import TradeJournalEvent
from web.services.journal_analytics import apply_journal_filters, summarize_close_events

router = APIRouter(prefix="/journal", tags=["journal"])


def _parse_iso_dt(s: str | None) -> datetime | None:
    if not s or not str(s).strip():
        return None
    try:
        raw = str(s).strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def _event_list(event_param: str | None) -> list[str] | None:
    if not event_param or not str(event_param).strip():
        return None
    parts = [x.strip() for x in str(event_param).split(",") if x.strip()]
    return parts or None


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


@router.get("/summary")
def journal_summary(
    _: str = Depends(require_token),
    db: Session = Depends(get_db_session),
    strategy: str | None = Query(None, description="策略键；无冒号则前缀匹配，如 turbo 匹配 turbo:ETHUSDT"),
    symbol: str | None = Query(None, description="合约，如 ETHUSDT"),
    from_utc: str | None = Query(None, description="ISO8601 开始时间（UTC）"),
    to_utc: str | None = Query(None, description="ISO8601 结束时间（UTC）"),
):
    """
    平仓汇总：笔数、胜/负/平、胜率、合计 PnL、平仓原因 Top。
    未传时间范围时默认最近 30 天（UTC）。
    """
    return summarize_close_events(
        db,
        strategy=strategy,
        symbol=symbol,
        from_utc=_parse_iso_dt(from_utc),
        to_utc=_parse_iso_dt(to_utc),
    )


@router.get("")
def list_journal(
    _: str = Depends(require_token),
    db: Session = Depends(get_db_session),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    strategy: str | None = Query(
        None,
        description="策略；无冒号则前缀匹配（turbo → 各 turbo:合约），含冒号则精确匹配",
    ),
    symbol: str | None = None,
    event: str | None = Query(
        None,
        description="事件类型，多个用逗号分隔，如 OPEN,CLOSE_FULL,CLOSE_PARTIAL",
    ),
    from_utc: str | None = Query(None, description="筛选 time_utc >= 该时刻（ISO8601 UTC）"),
    to_utc: str | None = Query(None, description="筛选 time_utc <= 该时刻（ISO8601 UTC）"),
):
    fq = select(func.count()).select_from(TradeJournalEvent)
    fq = apply_journal_filters(
        fq,
        strategy=strategy,
        symbol=symbol,
        events=_event_list(event),
        from_utc=_parse_iso_dt(from_utc),
        to_utc=_parse_iso_dt(to_utc),
    )
    total = db.execute(fq).scalar() or 0

    q = select(TradeJournalEvent).order_by(TradeJournalEvent.time_utc.desc())
    q = apply_journal_filters(
        q,
        strategy=strategy,
        symbol=symbol,
        events=_event_list(event),
        from_utc=_parse_iso_dt(from_utc),
        to_utc=_parse_iso_dt(to_utc),
    )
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
