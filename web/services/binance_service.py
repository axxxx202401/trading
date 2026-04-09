"""为 Web 进程提供 BinanceClient（与主程序共用环境变量配置）。"""
from __future__ import annotations

import sys
from pathlib import Path

_root = Path(__file__).resolve().parent.parent.parent
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

from binance.client import BinanceClient
from binance.config import BinanceConfig

_client: BinanceClient | None = None
_market_client: BinanceClient | None = None


def get_trading_client(_trading_root: Path) -> BinanceClient:
    global _client
    if _client is None:
        _client = BinanceClient(BinanceConfig())
    return _client


def get_market_client(trading_root: Path) -> BinanceClient:
    """testnet + extra_data_from_mainnet 时用主网拉行情/K 线。"""
    global _market_client
    cfg = BinanceConfig()
    if cfg.testnet and getattr(cfg, "extra_data_from_mainnet", True):
        mk = getattr(cfg, "mainnet_api_key", "") or ""
        ms = getattr(cfg, "mainnet_secret_key", "") or ""
        if mk and ms:
            _market_client = BinanceClient(
                cfg,
                rest_url=BinanceConfig.LIVE_REST_URL,
                api_key=mk,
                secret_key=ms,
            )
            return _market_client
    _market_client = BinanceClient(cfg)
    return _market_client


def get_klines_for_chart(
    trading_root: Path,
    symbol: str,
    interval: str = "1h",
    limit: int = 300,
) -> list:
    """K 线使用 market_client（主网公开数据更稳定）。"""
    c = get_market_client(trading_root)
    return c.get_klines(symbol=symbol, interval=interval, limit=limit)
