"""
Binance USDT-M Futures API SDK
"""
from __future__ import annotations

from .client import BinanceClient
from .config import BinanceConfig
from .websocket_client import BinanceWebSocket

__version__ = "1.0.0"
__all__ = ['BinanceClient', 'BinanceConfig', 'BinanceWebSocket']
