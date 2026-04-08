#!/usr/bin/env python3
"""从 PostgreSQL 表 trading_web.lora_training_samples 导出为 mlx-lm chat jsonl。

用法（在项目根）:
  export $(grep -v '^#' web/.env | xargs)
  python scripts/export_lora_training_samples_to_jsonl.py -o data/lora/export_from_db.jsonl

依赖与 Web 相同：DATABASE_URL、sqlalchemy、psycopg2-binary。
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
    ap = argparse.ArgumentParser(description="导出 LoRA 训练样本为 jsonl")
    ap.add_argument("-o", "--output", required=True, help="输出 .jsonl 路径")
    ap.add_argument("--since-id", type=int, default=0, help="仅导出 id 大于该值的行")
    ap.add_argument("--source", default=None, help="按 source 过滤（如 chat）")
    args = ap.parse_args()

    try:
        from dotenv import load_dotenv

        load_dotenv(os.path.join(_ROOT, "web", ".env"))
        load_dotenv(os.path.join(_ROOT, ".env"))
    except ImportError:
        pass

    from sqlalchemy import select

    from web.database import SessionLocal
    from web.models import LoraTrainingSample

    out_dir = os.path.dirname(os.path.abspath(args.output))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    sess = SessionLocal()
    n = 0
    try:
        q = select(LoraTrainingSample).where(LoraTrainingSample.id > args.since_id)
        if args.source:
            q = q.where(LoraTrainingSample.source == args.source)
        q = q.order_by(LoraTrainingSample.id.asc())
        rows = sess.execute(q).scalars().all()
        with open(args.output, "w", encoding="utf-8") as f:
            for row in rows:
                line = json.dumps(row.sample, ensure_ascii=False)
                f.write(line + "\n")
                n += 1
    finally:
        sess.close()

    print(f"已写入 {n} 行 -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
