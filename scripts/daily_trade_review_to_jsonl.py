#!/usr/bin/env python3
"""
日终：从 PostgreSQL ``trade_journal_events`` 读取某一 UTC 日的平仓记录（可选 ``--csv`` 离线），
调用本机 oMLX 生成复盘 JSON，追加到 data/lora/train_auto_append.jsonl。

用法:
  python3 scripts/daily_trade_review_to_jsonl.py
  python3 scripts/daily_trade_review_to_jsonl.py --date 2026-03-29
  python3 scripts/daily_trade_review_to_jsonl.py --dry-run

依赖: DATABASE_URL（读 PG）、OMLX 已启动；详见 docs/TRADE_JOURNAL_DB.md。
"""

from __future__ import annotations

import argparse
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


def main() -> int:
    from datetime import date, datetime, timedelta, timezone

    from llm.outcome_digest import run_daily_review_and_append

    ap = argparse.ArgumentParser(description="日终交易复盘 → jsonl（oMLX）")
    ap.add_argument(
        "--csv",
        default="",
        help="可选：显式使用本地 CSV（迁移/离线）；默认从 PostgreSQL 读",
    )
    ap.add_argument(
        "--jsonl",
        default=os.path.join(_ROOT, "data", "lora", "train_auto_append.jsonl"),
        help="追加写入的 jsonl",
    )
    ap.add_argument(
        "--date",
        default="",
        help="UTC 日期 YYYY-MM-DD，默认昨天",
    )
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="只打印 user payload，不调用模型、不写文件",
    )
    args = ap.parse_args()

    day: date | None = None
    if args.date.strip():
        day = date.fromisoformat(args.date.strip())
    else:
        day = (datetime.now(timezone.utc) - timedelta(days=1)).date()

    csv_arg = args.csv.strip()
    out = run_daily_review_and_append(
        args.jsonl,
        day_utc=day,
        csv_path=csv_arg if csv_arg else None,
        dry_run=args.dry_run,
    )
    if args.dry_run:
        print(out or "(无平仓记录)")
        return 0
    if out is None:
        src = csv_arg or "postgresql:trade_journal_events"
        print(f"无平仓记录或失败: UTC 日 {day} | {src}", file=sys.stderr)
        return 1
    print(f"已追加 1 条复盘样本 → {args.jsonl}")
    print(out[:800] + ("..." if len(out) > 800 else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
