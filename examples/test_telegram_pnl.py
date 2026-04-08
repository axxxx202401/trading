#!/usr/bin/env python3
"""
一次性测试：读取 binance/config.yaml 中的 Telegram 配置并发送测试消息；
可选拉取 24h/7d/30d 滚动费后盈亏并一并推送（需有效 API 密钥）。
"""
from __future__ import annotations

import os
import sys

# 项目根目录
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from binance.client import BinanceClient
from binance.config import BinanceConfig
from engine.account_reporter import log_hourly_pnl_report
from engine.telegram_notifier import load_telegram_notifier


def main() -> None:
    cfg_path = os.path.join(_ROOT, "binance", "config.yaml")
    tg = load_telegram_notifier(cfg_path if os.path.exists(cfg_path) else None)
    if not tg.enabled:
        print("Telegram 未启用：请在 binance/config.yaml 中配置 telegram.bot_token 与 chat_id")
        sys.exit(1)

    ok = tg.send("【测试】币安交易机器人 Telegram 配置正常。")
    print("测试消息发送:", "成功" if ok else "失败")

    if "--no-pnl" in sys.argv:
        return

    try:
        config = BinanceConfig(config_file=cfg_path) if os.path.exists(cfg_path) else BinanceConfig()
        client = BinanceClient(config)
        log_hourly_pnl_report(client, telegram=tg, tag="[测试-盈亏]")
    except Exception as e:
        print("拉取盈亏并推送时出错（仅测试消息可能已成功）:", e)
        sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
