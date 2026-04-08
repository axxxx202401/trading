#!/usr/bin/env python3
"""
走步实验报告：JSON / Markdown（与 ``backtest/walk_report.py`` 同源）。

用法（项目根，需可拉币安 K 线）::

  python3 scripts/backtest_walk_report.py --symbol ETHUSDT --interval 4h --days 60
  python3 scripts/backtest_walk_report.py --days 90 --oos-days 14 --json-out data/backtest/report.json

详见 docs/PROJECT_IMPROVEMENT_PLAN.md P1-1。
"""
from __future__ import annotations

import argparse
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


def main() -> int:
    from backtest.walk_report import dumps_json, report_to_markdown, run_walk_report

    ap = argparse.ArgumentParser(description="走步报告（信号扫描 JSON/Markdown）")
    ap.add_argument("--symbol", default="ETHUSDT")
    ap.add_argument("--interval", default="4h")
    ap.add_argument("--days", type=int, default=45)
    ap.add_argument("--entry", type=float, default=3.0, dest="entry_threshold")
    ap.add_argument("--strong", type=float, default=5.0, dest="strong_threshold")
    ap.add_argument("--min-bars", type=int, default=100)
    ap.add_argument("--oos-days", type=int, default=0, help=">0 且 <days 时额外拉最近 N 天作对比窗口")
    ap.add_argument("--csv", default="", help="可选：样本内逐 bar CSV")
    ap.add_argument("--json-out", default="", help="写出 JSON 文件")
    ap.add_argument("--markdown-out", default="", help="写出 Markdown 文件")
    args = ap.parse_args()

    oos = int(args.oos_days) if args.oos_days else None
    if oos == 0:
        oos = None

    csv_path = args.csv.strip() or None
    rep = run_walk_report(
        symbol=args.symbol,
        interval=args.interval,
        days=max(1, args.days),
        entry_threshold=args.entry_threshold,
        strong_threshold=args.strong_threshold,
        min_bars=max(20, args.min_bars),
        oos_days=oos,
        csv_path=csv_path,
    )
    js = dumps_json(rep)
    if args.json_out.strip():
        p = os.path.abspath(args.json_out.strip())
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(js)
        print("已写入 JSON:", p, file=sys.stderr)
    if args.markdown_out.strip():
        p = os.path.abspath(args.markdown_out.strip())
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(report_to_markdown(rep))
        print("已写入 Markdown:", p, file=sys.stderr)
    if not args.json_out.strip() and not args.markdown_out.strip():
        print(js)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
