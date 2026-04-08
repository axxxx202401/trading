#!/usr/bin/env python3
"""
通过币安 U 本位合约 API 查询成交与资金流水（与 PG 流水 / 可选 CSV 对账用）

用法:
  cd /path/to/trading && python examples/fetch_trade_history.py
  python examples/fetch_trade_history.py --symbol ETHUSDT --days 3
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timedelta, timezone

# 保证可导入项目根目录包
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from binance.client import BinanceClient
from binance.config import BinanceConfig


def main():
    parser = argparse.ArgumentParser(description="查询合约 userTrades + income")
    parser.add_argument("--symbol", default="ETHUSDT", help="交易对")
    parser.add_argument("--days", type=float, default=7, help="回溯天数")
    parser.add_argument("--income-type", default="", help="如 REALIZED_PNL / COMMISSION / FUNDING_FEE，空则不限")
    args = parser.parse_args()

    cfg = BinanceConfig(config_file=os.path.join(_ROOT, "binance", "config.yaml"))
    client = BinanceClient(cfg)

    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    start_ms = int((datetime.now(timezone.utc) - timedelta(days=args.days)).timestamp() * 1000)

    print("=" * 60)
    print(f"  测试网: {cfg.testnet} | 最近 {args.days} 天")
    print("=" * 60)

    print("\n--- 成交明细 userTrades (最近) ---")
    try:
        trades = client.get_user_trades(
            symbol=args.symbol, limit=50, start_time=start_ms, end_time=now_ms,
        )
        if not trades:
            print("  (无)")
        for t in trades[-20:]:
            tid = t.get("id")
            side = t.get("side")
            qty = t.get("qty")
            price = t.get("price")
            realized = t.get("realizedPnl")
            comm = t.get("commission")
            print(
                f"  id={tid} {side} qty={qty} @ {price} | "
                f"realizedPnl={realized} commission={comm}",
            )
    except Exception as e:
        print(f"  查询失败: {e}")

    it = args.income_type.strip() or None
    print("\n--- 资金流水 income ---")
    try:
        rows = client.get_income_history(
            symbol=args.symbol,
            income_type=it,
            start_time=start_ms,
            end_time=now_ms,
            limit=100,
        )
        if not rows:
            print("  (无，可去掉 --symbol 查全账户流水)")
        for r in rows[-30:]:
            print(
                f"  {r.get('incomeType')} {r.get('symbol', '')} "
                f"income={r.get('income')} asset={r.get('asset')} "
                f"time={r.get('time')}",
            )
    except Exception as e:
        print(f"  查询失败: {e}")

    print(
        "\n本地机器人流水（主存 PostgreSQL trade_journal_events；可选 CSV 见 data/trades_journal.csv）",
    )
    print("=" * 60)


if __name__ == "__main__":
    main()
