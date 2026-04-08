"""
日终复盘：从 PostgreSQL ``trade_journal_events``（或可选 CSV）汇总平仓，调用 oMLX 生成结构化复盘 JSON，追加到学习 jsonl。
不触发自动下单；训练时需与信号样本区分 system 角色（见 learning_log.append_chat_sample）。

详见 docs/TRADE_JOURNAL_DB.md。
"""

from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta, timezone
from typing import Any

from llm.learning_log import append_chat_sample
from llm.omlx_client import OMLXClient
from llm.prompts import SYSTEM_TRADE_REVIEW_ASSISTANT


def _parse_time_utc(raw: str) -> datetime | None:
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def load_journal_closes(csv_path: str) -> list[dict[str, Any]]:
    import csv

    if not os.path.isfile(csv_path):
        return []
    rows: list[dict[str, Any]] = []
    with open(csv_path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            ev = (row.get("event") or "").upper()
            if "CLOSE" not in ev:
                continue
            rows.append(dict(row))
    return rows


def filter_closes_for_utc_date(
    rows: list[dict[str, Any]], d: date
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in rows:
        t = _parse_time_utc(row.get("time_utc") or "")
        if t is None:
            continue
        if t.astimezone(timezone.utc).date() == d:
            out.append(row)
    return out


def build_daily_review_user_payload(
    closes: list[dict[str, Any]],
    day_utc: date,
) -> str:
    """供 SYSTEM_TRADE_REVIEW_ASSISTANT 使用的 user JSON 字符串。"""
    items = []
    for row in closes:
        items.append(
            {
                "time_utc": row.get("time_utc"),
                "strategy": row.get("strategy"),
                "symbol": row.get("symbol"),
                "side": row.get("side"),
                "pnl_usdt_est": row.get("pnl_usdt_est"),
                "reason": row.get("reason"),
            }
        )
    payload: dict[str, Any] = {
        "task": "daily_trade_review",
        "date_utc": day_utc.isoformat(),
        "close_count": len(items),
        "closes": items,
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def run_daily_review_and_append(
    jsonl_path: str,
    day_utc: date | None = None,
    *,
    csv_path: str | None = None,
    dry_run: bool = False,
) -> str | None:
    """
    对「指定 UTC 日」的平仓行调用 oMLX，将一条样本追加到 jsonl。
    默认从 PostgreSQL 读；若 ``csv_path`` 指向已存在文件则仅用该 CSV（迁移/离线）。
    day_utc 默认昨天（UTC）。
    返回模型回复文本；无平仓或失败时返回 None。
    """
    if day_utc is None:
        day_utc = (datetime.now(timezone.utc) - timedelta(days=1)).date()

    if csv_path and os.path.isfile(csv_path):
        closes = filter_closes_for_utc_date(load_journal_closes(csv_path), day_utc)
    else:
        from engine.trade_journal_pg import fetch_close_rows_for_utc_date

        closes = fetch_close_rows_for_utc_date(day_utc)
    if not closes:
        return None

    user_content = build_daily_review_user_payload(closes, day_utc)
    if dry_run:
        return user_content

    client = OMLXClient()
    assistant = client.chat(
        [
            {"role": "system", "content": SYSTEM_TRADE_REVIEW_ASSISTANT},
            {"role": "user", "content": user_content},
        ],
        temperature=0.25,
        max_tokens=1536,
    )
    append_chat_sample(
        jsonl_path,
        user_content,
        assistant.strip(),
        system_content=SYSTEM_TRADE_REVIEW_ASSISTANT,
    )
    return assistant
