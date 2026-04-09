"""加载配置与策略 profile；独立进程与 Web 内嵌机器人共用。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from binance.client import BinanceClient
from binance.config import BinanceConfig
from engine.logging_bootstrap import get_main_logger, setup_project_logging
from strategy.profile import TradingProfile, load_profiles

logger = get_main_logger()


def _project_root() -> str:
    return str(Path(__file__).resolve().parent.parent)


def load_bot_runtime() -> tuple[BinanceConfig, list[TradingProfile]]:
    """从环境变量加载 BinanceConfig，策略 profile 仅来自 PostgreSQL。"""
    try:
        from llm.settings import load_llm_section

        load_llm_section()
    except Exception as e:
        logger.warning("加载 llm 配置失败（将仅用环境变量）: %s", e)

    config = BinanceConfig()

    try:
        balance = BinanceClient(config).get_usdt_balance()
    except Exception:
        balance = 5000.0

    profiles = load_profiles(account_balance=balance)
    return config, profiles


def run_standalone_bot() -> None:
    """
    无 Web、仅命令行运行 MultiStrategyBot（调试/调度用）。
    默认不要与已通过 scripts/start_web.sh 启动的 Web 进程同时跑两套机器人。
    """
    setup_project_logging(_project_root())
    config, profiles = load_bot_runtime()

    if not profiles:
        logger.error("没有启用的策略，退出")
        sys.exit(1)

    from engine.multi_strategy_bot import MultiStrategyBot

    bot = MultiStrategyBot(config, profiles)
    bot.start()
