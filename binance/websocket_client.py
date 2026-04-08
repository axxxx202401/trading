"""
币安 U 本位合约 WebSocket 客户端
支持行情流 + 用户数据流
"""
from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable

import websocket

from .config import BinanceConfig

logger = logging.getLogger(__name__)


class BinanceWebSocket:
    """币安合约 WebSocket 客户端"""

    def __init__(self, config: BinanceConfig):
        self.config = config
        self.base_url = config.ws_url

        self._ws_market: websocket.WebSocketApp | None = None
        self._ws_user: websocket.WebSocketApp | None = None

        self._callbacks: dict[str, Callable] = {}
        self._streams: list[str] = []

        self._connected_market = False
        self._connected_user = False
        self._running = False

        self._listen_key: str | None = None
        self._keepalive_thread: threading.Thread | None = None

    # ─── 行情流 ──────────────────────────────────────────────

    def subscribe_kline(self, symbol: str, interval: str, callback: Callable):
        """订阅 K 线流"""
        stream = f"{symbol.lower()}@kline_{interval}"
        self._add_stream(stream, callback)

    def subscribe_ticker(self, symbol: str, callback: Callable):
        """订阅 24h 行情流"""
        stream = f"{symbol.lower()}@ticker"
        self._add_stream(stream, callback)

    def subscribe_mini_ticker(self, symbol: str, callback: Callable):
        """订阅迷你行情"""
        stream = f"{symbol.lower()}@miniTicker"
        self._add_stream(stream, callback)

    def subscribe_mark_price(self, symbol: str, callback: Callable, speed: str = "1s"):
        """订阅标记价格（含资金费率）"""
        stream = f"{symbol.lower()}@markPrice@{speed}"
        self._add_stream(stream, callback)

    def subscribe_depth(self, symbol: str, callback: Callable, levels: int = 10, speed: str = "500ms"):
        """订阅订单簿深度"""
        stream = f"{symbol.lower()}@depth{levels}@{speed}"
        self._add_stream(stream, callback)

    def subscribe_agg_trade(self, symbol: str, callback: Callable):
        """订阅归集成交"""
        stream = f"{symbol.lower()}@aggTrade"
        self._add_stream(stream, callback)

    def subscribe_force_order(self, symbol: str, callback: Callable):
        """订阅单币种强平订单"""
        stream = f"{symbol.lower()}@forceOrder"
        self._add_stream(stream, callback)

    def subscribe_all_force_orders(self, callback: Callable):
        """订阅全市场强平订单流（检测级联清算）"""
        stream = "!forceOrder@arr"
        self._add_stream(stream, callback)

    def _add_stream(self, stream: str, callback: Callable):
        self._streams.append(stream)
        self._callbacks[stream] = callback
        logger.info("注册行情流: %s", stream)

    # ─── 连接行情流 ──────────────────────────────────────────

    def connect_market(self):
        """连接行情流（组合多个 stream）"""
        if not self._streams:
            logger.warning("没有注册任何行情流")
            return

        if self._ws_market and self._connected_market:
            logger.warning("行情流已连接")
            return

        streams = "/".join(self._streams)
        url = f"{self.base_url}/stream?streams={streams}"
        logger.info("连接行情流: %s", url)

        self._ws_market = websocket.WebSocketApp(
            url,
            on_open=self._on_market_open,
            on_message=self._on_market_message,
            on_error=self._on_error,
            on_close=self._on_market_close,
            on_pong=self._on_pong,
        )

        self._running = True
        t = threading.Thread(
            target=self._ws_market.run_forever,
            kwargs={"ping_interval": 60, "ping_timeout": 10},
            daemon=True,
        )
        t.start()
        time.sleep(2)

    def _on_market_open(self, ws):
        logger.info("行情流连接已建立")
        self._connected_market = True

    def _on_market_message(self, ws, message):
        try:
            data = json.loads(message)
            stream = data.get("stream", "")
            payload = data.get("data", data)

            if stream in self._callbacks:
                self._callbacks[stream](payload)
        except Exception as e:
            logger.error("处理行情消息失败: %s", e)

    def _on_market_close(self, ws, code, msg):
        logger.warning("行情流断开: code=%s msg=%s", code, msg)
        self._connected_market = False
        if self._running:
            logger.info("5 秒后重连行情流...")
            time.sleep(5)
            self._reconnect_market()

    def _reconnect_market(self):
        """重连行情流"""
        try:
            self.connect_market()
        except Exception as e:
            logger.error("重连行情流失败: %s", e)

    # ─── 用户数据流 ──────────────────────────────────────────

    def connect_user_stream(self, listen_key: str, callback: Callable):
        """
        连接用户数据流

        listen_key: 通过 BinanceClient.create_listen_key() 获取
        callback: 统一回调，data 中 "e" 字段区分事件类型:
                  - ACCOUNT_UPDATE  账户更新
                  - ORDER_TRADE_UPDATE  订单更新
                  - MARGIN_CALL  追保通知
        """
        self._listen_key = listen_key
        self._callbacks["__user__"] = callback

        url = f"{self.base_url}/ws/{listen_key}"
        logger.info("连接用户数据流")

        self._ws_user = websocket.WebSocketApp(
            url,
            on_open=self._on_user_open,
            on_message=self._on_user_message,
            on_error=self._on_error,
            on_close=self._on_user_close,
            on_pong=self._on_pong,
        )

        t = threading.Thread(
            target=self._ws_user.run_forever,
            kwargs={"ping_interval": 60, "ping_timeout": 10},
            daemon=True,
        )
        t.start()
        time.sleep(1)

    def _on_user_open(self, ws):
        logger.info("用户数据流连接已建立")
        self._connected_user = True

    def _on_user_message(self, ws, message):
        try:
            data = json.loads(message)
            cb = self._callbacks.get("__user__")
            if cb:
                cb(data)
        except Exception as e:
            logger.error("处理用户数据消息失败: %s", e)

    def _on_user_close(self, ws, code, msg):
        logger.warning("用户数据流断开: code=%s msg=%s", code, msg)
        self._connected_user = False

    # ─── 公共回调 ─────────────────────────────────────────────

    def _on_error(self, ws, error):
        logger.error("WebSocket 错误: %s", error)

    def _on_pong(self, ws, message):
        pass

    # ─── 生命周期 ─────────────────────────────────────────────

    @property
    def is_market_connected(self) -> bool:
        return self._connected_market

    @property
    def is_user_connected(self) -> bool:
        return self._connected_user

    def close(self):
        """关闭所有连接"""
        self._running = False
        if self._ws_market:
            self._ws_market.close()
        if self._ws_user:
            self._ws_user.close()
        logger.info("WebSocket 连接已全部关闭")
