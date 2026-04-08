#!/usr/bin/env python3
"""
验证 openOrders + openAlgoOrders，并可选在测试网小额市价开仓后挂 SL/TP（与主程序同一套 API）。

用法:
  python3 examples/test_place_sl_tp.py                    # 仅打印快照（含条件单）
  python3 examples/test_place_sl_tp.py --roundtrip        # 开多 → 挂 SL/TP → 暂停，按 Enter 后再撤单平仓
  python3 examples/test_place_sl_tp.py --roundtrip --keep-open   # 挂好后直接退出，不撤单不平仓（自行 App 检查/处理）
  python3 examples/test_place_sl_tp.py --roundtrip --full-tp      # 止盈=全部平仓(closePosition)，与网页条件单展示一致
  python3 examples/test_place_sl_tp.py --roundtrip --immediate-cleanup  # 挂好后立刻撤单平仓（自动化用）
"""
from __future__ import annotations

import argparse
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from binance.client import BinanceClient
from binance.config import BinanceConfig
from engine.exchange_snapshot import log_exchange_snapshot


def _ticker_last(client: BinanceClient, symbol: str) -> float:
    data = client.get_ticker_price(symbol)
    if isinstance(data, list) and data:
        return float(data[0]["price"])
    return float(data["price"])


def main() -> None:
    parser = argparse.ArgumentParser(description="挂单快照 / 测试网 SL+TP")
    parser.add_argument(
        "--roundtrip",
        action="store_true",
        help="仅在 testnet=true 时：市价开多 → place_stop_take_profit_batch → 默认等待 Enter 再清理",
    )
    parser.add_argument(
        "--keep-open",
        action="store_true",
        help="与 --roundtrip 合用：挂好 SL/TP 后直接退出，不撤单、不平仓，便于长时间在 App 核对",
    )
    parser.add_argument(
        "--immediate-cleanup",
        action="store_true",
        help="与 --roundtrip 合用：挂好后立即撤单并市价平多（不等 Enter）",
    )
    parser.add_argument("--symbol", default="ETHUSDT")
    parser.add_argument(
        "--full-tp",
        action="store_true",
        help="止盈使用 closePosition（与网页「市价止盈/全部平仓」一致）；默认用半仓数量止盈",
    )
    args = parser.parse_args()

    if args.keep_open and args.immediate_cleanup:
        print("--keep-open 与 --immediate-cleanup 互斥")
        sys.exit(2)

    cfg_path = os.path.join(ROOT, "binance", "config.yaml")
    config = BinanceConfig(config_file=cfg_path if os.path.isfile(cfg_path) else None)
    client = BinanceClient(config)

    print("=== 快照（应与 App：基础单 + 条件单 一致）===")
    log_exchange_snapshot(client, tag="[test_place_sl_tp]")

    if not args.roundtrip:
        print(
            "\n未使用 --roundtrip，仅查询。若要测试网实测开仓+止盈止损，请加: "
            "python3 examples/test_place_sl_tp.py --roundtrip",
        )
        return

    if not config.testnet:
        print("已拒绝：config.testnet=false。主网请勿用本脚本自动测单。")
        sys.exit(1)

    symbol = args.symbol
    client.cancel_all_orders(symbol)
    time.sleep(0.35)

    price = _ticker_last(client, symbol)
    # 满足常见最小名义价值（约 20 USDT）；若仍报错请略调大数量
    qty = max(25.0 / price, 0.002)
    qty = round(qty, 3)

    print(f"\n--- 市价开多 {symbol} qty={qty} @ ~{price} ---")
    client.market_open_long(symbol, qty)
    t0 = time.time()
    while time.time() - t0 < 6.0:
        if client.has_open_position(symbol, "LONG"):
            break
        time.sleep(0.25)
    if not client.has_open_position(symbol, "LONG"):
        print("开仓后仍未检测到多仓，请查看测试网余额/最小下单量")
        return

    sl = round(price * 0.96, 2)
    tp = round(price * 1.04, 2)
    if args.full_tp:
        print(
            f"--- place_stop_take_profit_batch LONG SL={sl} TP={tp} "
            f"(止盈=closePosition 全部平仓，与网页一致) ---",
        )
        client.place_stop_take_profit_batch(
            symbol, "LONG", sl, tp, qty, tp_full_close=True,
        )
    else:
        print(f"--- place_stop_take_profit_batch LONG SL={sl} TP={tp} (TP 数量=半仓 reduceOnly) ---")
        client.place_stop_take_profit_batch(
            symbol, "LONG", sl, tp, qty * 0.5, tp_full_close=False,
        )

    log_exchange_snapshot(client, tag="[test_place_sl_tp 已挂 SL/TP]")

    print(
        "\n已在测试网挂好多仓 + 条件止盈/止损，请到 App（仓位 / 当前委托→条件单）核对。\n"
        f"  交易对: {symbol}  数量: {qty}  SL≈{sl}  TP≈{tp}",
    )

    if args.keep_open:
        print(
            "\n已使用 --keep-open：脚本退出，不撤单、不平仓。\n"
            "处理完毕后请自行在 App 或 API 撤销条件单并平仓。",
        )
        return

    if not args.immediate_cleanup:
        try:
            input(
                "\n核对完成后，按 Enter 将执行：撤全部单 + 市价平多 … "
                "（若不想自动平仓，可先 Ctrl+C 退出，再手动处理）\n",
            )
        except EOFError:
            print("\n无标准输入，跳过清理（等价于保留挂单）。如需自动清理请加 --immediate-cleanup")
            return

    print("\n--- 撤全部单并市价平多 ---")
    client.cancel_all_orders(symbol)
    client.market_close_long(symbol, qty)
    time.sleep(0.35)
    log_exchange_snapshot(client, tag="[test_place_sl_tp 清理后]")


if __name__ == "__main__":
    main()
