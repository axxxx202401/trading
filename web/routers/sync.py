from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from web.deps import get_db_session, require_token
from web.services.journal_sync import sync_csv_to_db
from web.settings import get_settings

router = APIRouter(prefix="/sync", tags=["sync"])


@router.post("/journal")
def sync_journal(
    _: str = Depends(require_token),
    db: Session = Depends(get_db_session),
):
    """将本地 ``data/trades_journal.csv`` 增量导入 PG（历史迁移；日常以 PG 直写为准）。见 docs/TRADE_JOURNAL_DB.md。"""
    s = get_settings()
    path = s.trading_root / "data" / "trades_journal.csv"
    result = sync_csv_to_db(db, path)
    db.commit()
    return result
