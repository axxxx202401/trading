#!/usr/bin/env python3
"""
P0 参数调优：更新 PostgreSQL strategy_templates 中的关键参数。

修改内容：
- swing: entry_threshold 3.5, use_trend_alignment=True, require_full_extra_inputs=True,
         max_risk_usdt_per_trade=20
- scalp: entry_threshold 3.2, tp_ratio 3.0, max_risk_usdt_per_trade=18

用法::

    python3 scripts/p0_tune_db_params.py
    python3 scripts/p0_tune_db_params.py --dry-run
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SWING_PATCH: dict = {
    "entry_threshold": 3.5,
    "use_trend_alignment": True,
    "require_full_extra_inputs": True,
    "max_risk_usdt_per_trade": 20.0,
    "max_risk_pct_of_capital": 0.015,
}

SCALP_PATCH: dict = {
    "entry_threshold": 3.2,
    "tp_ratio": 3.0,
    "max_risk_usdt_per_trade": 18.0,
    "max_risk_pct_of_capital": 0.015,
}


def deep_merge(base: dict, patch: dict) -> dict:
    out = dict(base)
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="只打印变更，不写库")
    args = ap.parse_args()

    try:
        from web.database import SessionLocal
        from web.models import StrategyTemplate
    except ImportError as e:
        print("导入失败:", e, file=sys.stderr)
        return 1

    patches = {"swing": SWING_PATCH, "scalp": SCALP_PATCH}
    with SessionLocal() as db:
        rows = db.query(StrategyTemplate).order_by(StrategyTemplate.id.asc()).all()
        if not rows:
            print("无 strategy_templates 记录")
            return 1
        for t in rows:
            kind = (t.base_kind or "").strip().lower()
            if kind not in patches:
                continue
            before = dict(t.params or {})
            merged = deep_merge(before, patches[kind])
            changed = {k: (before.get(k), v) for k, v in patches[kind].items() if before.get(k) != v}
            print(f"\n--- {t.name!r} ({kind}) id={t.id}")
            if changed:
                for k, (old, new) in changed.items():
                    print(f"  {k}: {old} -> {new}")
            else:
                print("  (无变化)")
            if not args.dry_run:
                t.params = merged
        if not args.dry_run:
            db.commit()
            print("\n已写入数据库。请重启交易进程或等待热重载（~120s）使参数生效。")
        else:
            print("\n--dry-run：未写入")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
