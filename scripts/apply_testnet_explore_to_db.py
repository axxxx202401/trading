#!/usr/bin/env python3
"""
将测试网探索参数合并进 PostgreSQL ``strategy_templates``（按 base_kind=swing / scalp）。

适用：``binance/config.yaml`` 中 ``strategy_source: database``，策略来自 Web 策略库，
修改 profile.py 默认值不会自动同步到 DB。

用法（项目根、已配置 ``web/.env`` 的 ``DATABASE_URL``）::

    python3 scripts/apply_testnet_explore_to_db.py
    python3 scripts/apply_testnet_explore_to_db.py --dry-run
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from strategy.testnet_explore_defaults import (
    SCALP_EXPLORE,
    SWING_EXPLORE,
    deep_merge,
)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="只打印合并结果，不写库")
    args = ap.parse_args()

    try:
        from web.database import SessionLocal
        from web.models import StrategyTemplate
    except ImportError as e:
        print("导入失败（需在项目根且已安装依赖）:", e, file=sys.stderr)
        return 1

    patches = {"swing": SWING_EXPLORE, "scalp": SCALP_EXPLORE}
    with SessionLocal() as db:
        rows = db.query(StrategyTemplate).order_by(StrategyTemplate.id.asc()).all()
        if not rows:
            print("无 strategy_templates 记录；请先在 Web 导入策略或执行迁移。")
            return 1
        for t in rows:
            kind = (t.base_kind or "").strip().lower()
            if kind not in patches:
                continue
            before = dict(t.params or {})
            merged = deep_merge(before, patches[kind])
            print(f"--- {t.name!r} ({kind}) id={t.id}")
            print(json.dumps(merged, ensure_ascii=False, indent=2)[:4000])
            if len(json.dumps(merged, ensure_ascii=False)) > 4000:
                print("... (truncated)")
            if not args.dry_run:
                t.params = merged
        if not args.dry_run:
            db.commit()
            print("已写入数据库；请重启交易进程使模板生效。")
        else:
            print("--dry-run：未写入")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
