"""
币安 U 本位合约 — 基础用法示例

演示 REST API 调用:
  - 查询余额
  - 获取行情
  - 获取 K 线
  - 获取资金费率
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from binance.client import BinanceClient
from binance.config import BinanceConfig


def main():
    config = BinanceConfig(testnet=True)
    client = BinanceClient(config)

    print("=" * 50)
    print("币安 U 本位合约 — 基础用法示例")
    print(f"环境: {'测试网' if config.testnet else '实盘'}")
    print("=" * 50)

    # 1. 查询余额
    print("\n1. 查询 USDT 余额:")
    try:
        balance = client.get_usdt_balance()
        print(f"   可用余额: {balance:.2f} USDT")
    except Exception as e:
        print(f"   查询失败: {e}")

    # 2. 获取行情
    print("\n2. 获取当前价格:")
    for symbol in ["BTCUSDT", "ETHUSDT", "SOLUSDT"]:
        try:
            ticker = client.get_ticker_price(symbol)
            if isinstance(ticker, dict):
                print(f"   {symbol}: {ticker.get('price', '?')} USDT")
        except Exception as e:
            print(f"   {symbol}: 获取失败 {e}")

    # 3. 获取 K 线
    print("\n3. 获取 BTC 4H K线 (最近 5 根):")
    try:
        klines = client.get_klines("BTCUSDT", "4h", limit=5)
        for k in klines:
            print(f"   开={k[1]} 高={k[2]} 低={k[3]} 收={k[4]} 量={k[5]}")
    except Exception as e:
        print(f"   获取失败: {e}")

    # 4. 获取资金费率
    print("\n4. 获取 BTC 最近资金费率:")
    try:
        rates = client.get_funding_rate("BTCUSDT", limit=3)
        for r in rates:
            print(f"   费率: {r.get('fundingRate', '?')} 时间: {r.get('fundingTime', '?')}")
    except Exception as e:
        print(f"   获取失败: {e}")

    # 5. 获取持仓
    print("\n5. 查询当前持仓:")
    try:
        positions = client.get_positions()
        if positions:
            for p in positions:
                print(f"   {p['symbol']} amt={p['positionAmt']} PnL={p.get('unRealizedProfit', '?')}")
        else:
            print("   无持仓")
    except Exception as e:
        print(f"   查询失败: {e}")

    print("\n" + "=" * 50)
    print("示例完成")


if __name__ == "__main__":
    main()
