#!/usr/bin/env python3
"""
快速回测脚本：从币安拉取 K 线，跑伪撮合回测。

用法::

    python3 scripts/run_backtest.py --symbol BTCUSDT --interval 4h --days 90
    python3 scripts/run_backtest.py --symbol ETHUSDT --interval 1h --days 30
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main() -> int:
    ap = argparse.ArgumentParser(description="伪撮合回测")
    ap.add_argument("--symbol", default="BTCUSDT")
    ap.add_argument("--interval", default="4h")
    ap.add_argument("--days", type=int, default=60)
    ap.add_argument("--capital", type=float, default=10000.0)
    ap.add_argument("--risk", type=float, default=0.01)
    ap.add_argument("--max-risk", type=float, default=20.0)
    ap.add_argument("--tp-ratio", type=float, default=2.0)
    ap.add_argument("--sl-mult", type=float, default=2.0)
    ap.add_argument("--entry-th", type=float, default=3.5)
    ap.add_argument("--strong-th", type=float, default=6.0)
    args = ap.parse_args()

    from backtest.engine import BacktestConfig, run_backtest
    from backtest.kline_fetch import fetch_klines_range
    from binance.client import BinanceClient
    from binance.config import BinanceConfig

    config = BinanceConfig()
    client = BinanceClient(config)

    end_ms = int(time.time() * 1000)
    start_ms = end_ms - args.days * 86400 * 1000

    print(f"拉取 {args.symbol} {args.interval} K线 ({args.days}天)...")
    klines = fetch_klines_range(client, args.symbol, args.interval, start_ms, end_ms)
    if not klines:
        print("无 K 线数据")
        return 1

    opens = [float(k[1]) for k in klines]
    highs = [float(k[2]) for k in klines]
    lows = [float(k[3]) for k in klines]
    closes = [float(k[4]) for k in klines]
    volumes = [float(k[5]) for k in klines]

    print(f"K 线数量: {len(closes)}，开始回测...")

    bt_cfg = BacktestConfig(
        initial_capital=args.capital,
        risk_per_trade=args.risk,
        max_risk_usdt=args.max_risk,
        stop_loss_atr_mult=args.sl_mult,
        tp_ratio=args.tp_ratio,
        entry_threshold=args.entry_th,
        strong_threshold=args.strong_th,
    )

    result = run_backtest(opens, highs, lows, closes, volumes, bt_cfg)
    summary = result.summary()

    print("\n" + "=" * 50)
    print(f"回测结果: {args.symbol} {args.interval} ({args.days}天)")
    print("=" * 50)
    for k, v in summary.items():
        print(f"  {k}: {v}")
    print("=" * 50)

    out_path = ROOT / "data" / f"backtest_{args.symbol}_{args.interval}_{args.days}d.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"\n结果已保存: {out_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
