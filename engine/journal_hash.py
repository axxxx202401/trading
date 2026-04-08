"""交易流水行哈希：journal_sync（CSV→PG）与 TradeJournal（直写 PG）共用，用于去重。"""
from __future__ import annotations

import hashlib


def trade_journal_row_hash(
    time_utc: str,
    strategy: str,
    symbol: str,
    side: str,
    event: str,
    qty: str,
    pnl_usdt_est: str,
    reason: str,
) -> str:
    raw = "|".join(
        [
            (time_utc or "").strip(),
            (strategy or "").strip(),
            (symbol or "").strip(),
            (side or "").strip(),
            (event or "").strip(),
            (qty or "").strip(),
            (pnl_usdt_est or "").strip(),
            (reason or "").strip(),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
