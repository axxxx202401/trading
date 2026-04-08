"""CSV trades_journal → PostgreSQL 增量同步（主流程已直写 PG；本接口用于历史 CSV 一次性补录）。"""
from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from engine.journal_hash import trade_journal_row_hash
from web.models import TradeJournalEvent


def _row_hash(row: dict[str, str]) -> str:
    return trade_journal_row_hash(
        row.get("time_utc") or "",
        row.get("strategy") or "",
        row.get("symbol") or "",
        row.get("side") or "",
        row.get("event") or "",
        row.get("qty") or "",
        row.get("pnl_usdt_est") or "",
        row.get("reason") or "",
    )


def _parse_ts(s: str) -> datetime:
    s = (s or "").strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)


def sync_csv_to_db(session: Session, csv_path: Path) -> dict[str, Any]:
    if not csv_path.is_file():
        return {"inserted": 0, "skipped": 0, "total_rows": 0, "error": "file_missing"}

    inserted = 0
    skipped = 0
    total = 0

    with open(csv_path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            total += 1
            h = _row_hash(row)
            ex = session.execute(
                select(TradeJournalEvent.id).where(TradeJournalEvent.source_hash == h)
            ).scalar()
            if ex:
                skipped += 1
                continue
            try:
                t = _parse_ts(row.get("time_utc") or "")
            except Exception:
                skipped += 1
                continue
            pnl = (row.get("pnl_usdt_est") or "").strip() or None
            session.add(
                TradeJournalEvent(
                    time_utc=t,
                    strategy=(row.get("strategy") or "").strip() or "?",
                    symbol=(row.get("symbol") or "").strip() or "?",
                    side=(row.get("side") or "").strip() or "?",
                    event=(row.get("event") or "").strip() or "?",
                    qty=(row.get("qty") or "").strip() or "0",
                    pnl_usdt_est=pnl,
                    reason=(row.get("reason") or "").strip(),
                    note=(row.get("note") or "").strip(),
                    source_hash=h,
                )
            )
            inserted += 1

    return {"inserted": inserted, "skipped": skipped, "total_rows": total}
