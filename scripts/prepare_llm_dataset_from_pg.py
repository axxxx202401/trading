#!/usr/bin/env python3
"""
从 PostgreSQL ``trade_journal_events`` 导出平仓类事件为 NDJSON（每行一条 JSON），
便于与 ``market_strategy_context.jsonl`` 按时间戳做离线关联，或经人工/脚本转为 chat 格式再并入 LoRA。

用法:
  python3 scripts/prepare_llm_dataset_from_pg.py
  python3 scripts/prepare_llm_dataset_from_pg.py --days 90 --out data/lora/pg_closes_export.ndjson

依赖: 环境变量 ``DATABASE_URL``（与 Web / 主程序一致），见 docs/TRADE_JOURNAL_DB.md。
"""

from __future__ import annotations

import argparse
import json
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


def main() -> int:
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import select

    from web.database import SessionLocal
    from web.models import TradeJournalEvent

    ap = argparse.ArgumentParser(description="PG 平仓流水 → NDJSON（供 LLM 数据集准备）")
    ap.add_argument("--days", type=int, default=90, help="回溯天数（UTC）")
    ap.add_argument(
        "--out",
        default=os.path.join(_ROOT, "data", "lora", "pg_closes_export.ndjson"),
        help="输出 NDJSON 路径",
    )
    ap.add_argument(
        "--events",
        default="CLOSE_FULL,CLOSE_PARTIAL",
        help="逗号分隔事件类型",
    )
    args = ap.parse_args()
    days = max(1, min(int(args.days), 3650))
    evs = {x.strip() for x in args.events.split(",") if x.strip()}
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    sess = SessionLocal()
    try:
        rows = list(
            sess.execute(
                select(TradeJournalEvent)
                .where(
                    TradeJournalEvent.time_utc >= cutoff,
                    TradeJournalEvent.event.in_(evs),
                )
                .order_by(TradeJournalEvent.time_utc.asc())
            ).scalars().all()
        )
    finally:
        sess.close()

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    n = 0
    with open(args.out, "w", encoding="utf-8") as f:
        for r in rows:
            line = {
                "schema_version": 1,
                "kind": "trade_journal_close",
                "time_utc": r.time_utc.isoformat(),
                "strategy": r.strategy,
                "symbol": r.symbol,
                "side": r.side,
                "event": r.event,
                "qty": r.qty,
                "pnl_usdt_est": r.pnl_usdt_est,
                "reason": (r.reason or "")[:2000],
            }
            f.write(json.dumps(line, ensure_ascii=False, separators=(",", ":")) + "\n")
            n += 1
    print(f"已写入 {n} 条 → {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
