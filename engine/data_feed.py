"""
数据采集层

负责:
- 通过 REST 拉取历史 K 线
- 通过 WebSocket 接收实时 K 线更新
- 维护每个交易对的 OHLCV 缓存
- 获取资金费率、多空比等辅助数据
- 采集市场结构数据（主动买卖量、持仓量、清算）
- 获取恐惧贪婪指数
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import requests

from binance.client import BinanceClient
from binance.websocket_client import BinanceWebSocket

logger = logging.getLogger(__name__)


def _interval_minutes(iv: str) -> float:
    """
    将币安 K 线周期转为「约分钟数」，用于比较长短（1m < 5m < 1h < 4h）。
    合并策略周期后经 sorted() 的字母序不可靠，不得用于判断哪根 K 线更新鲜。
    """
    s = (iv or "").strip()
    if not s:
        return 1e12
    last = s[-1]
    head = s[:-1]
    try:
        n = float(head)
    except (TypeError, ValueError):
        return 1e12
    if last == "M":
        return n * 30 * 1440.0
    low = last.lower()
    if low == "m":
        return n
    if low == "h":
        return n * 60.0
    if low == "d":
        return n * 1440.0
    if low == "w":
        return n * 10080.0
    return 1e12


@dataclass
class KlineBuffer:
    """K 线数据缓存"""
    symbol: str
    interval: str
    opens: list[float] = field(default_factory=list)
    highs: list[float] = field(default_factory=list)
    lows: list[float] = field(default_factory=list)
    closes: list[float] = field(default_factory=list)
    volumes: list[float] = field(default_factory=list)
    timestamps: list[int] = field(default_factory=list)
    max_size: int = 200

    def append(self, ts: int, o: float, h: float, low: float, c: float, v: float):
        if self.timestamps and ts == self.timestamps[-1]:
            self.opens[-1] = o
            self.highs[-1] = h
            self.lows[-1] = low
            self.closes[-1] = c
            self.volumes[-1] = v
            return

        self.timestamps.append(ts)
        self.opens.append(o)
        self.highs.append(h)
        self.lows.append(low)
        self.closes.append(c)
        self.volumes.append(v)

        if len(self.timestamps) > self.max_size:
            self.timestamps.pop(0)
            self.opens.pop(0)
            self.highs.pop(0)
            self.lows.pop(0)
            self.closes.pop(0)
            self.volumes.pop(0)

    @property
    def size(self) -> int:
        return len(self.closes)

    @property
    def last_close(self) -> float:
        return self.closes[-1] if self.closes else 0.0


@dataclass
class MarketStructureData:
    """市场结构数据快照"""
    taker_buy_sell_ratio: float | None = None
    taker_buy_vol: float | None = None
    taker_sell_vol: float | None = None
    open_interest: float | None = None
    open_interest_change_pct: float | None = None
    updated_at: float = 0.0


@dataclass
class LiquidationTracker:
    """清算数据追踪器（滑动窗口）"""
    long_liquidations: float = 0.0
    short_liquidations: float = 0.0
    window_start: float = field(default_factory=time.time)
    window_seconds: int = 3600

    def add(self, side: str, qty: float, price: float):
        self._maybe_reset()
        notional = qty * price
        if side == "SELL":
            self.long_liquidations += notional
        else:
            self.short_liquidations += notional

    def _maybe_reset(self):
        now = time.time()
        if now - self.window_start > self.window_seconds:
            self.long_liquidations = 0.0
            self.short_liquidations = 0.0
            self.window_start = now

    @property
    def asymmetry(self) -> float:
        total = self.long_liquidations + self.short_liquidations
        if total == 0:
            return 0.0
        return (self.long_liquidations - self.short_liquidations) / total


class DataFeed:
    """数据采集管理器"""

    def __init__(
        self,
        client: BinanceClient,
        ws: BinanceWebSocket,
        symbols: list[str] | None = None,
        intervals: list[str] | None = None,
        market_client: BinanceClient | None = None,
    ):
        # client：下单/账户/K 线等与 testnet 开关一致
        self.client = client
        # _market_client：结构/情绪/费率等；测试网时可指向主网公开 REST
        self._market_client = market_client or client
        self.ws = ws
        if not symbols:
            raise ValueError(
                "DataFeed 必须传入非空 symbols，禁止隐式默认合约；"
                "合约应来自 config / symbol_strategy_bindings 合并后的 universe。"
            )
        self.symbols = list(symbols)
        self.intervals = intervals or ["4h", "1h"]

        self.buffers: dict[str, KlineBuffer] = {}
        self._on_kline_close_callbacks: list[Callable] = []

        self.market_structure: dict[str, MarketStructureData] = {}
        self.liquidations: dict[str, LiquidationTracker] = {}
        self._fear_greed_index: int | None = None
        self._fear_greed_updated: float = 0.0
        self._global_ls_ratio: dict[str, float | None] = {}
        self._top_ls_ratio: dict[str, float | None] = {}
        self._basis_pct: dict[str, float | None] = {}
        self._funding_trend: dict[str, float | None] = {}

        for symbol in self.symbols:
            self.market_structure[symbol] = MarketStructureData()
            self.liquidations[symbol] = LiquidationTracker()
            self._global_ls_ratio[symbol] = None
            self._top_ls_ratio[symbol] = None
            self._basis_pct[symbol] = None
            self._funding_trend[symbol] = None
            for interval in self.intervals:
                key = f"{symbol}_{interval}"
                self.buffers[key] = KlineBuffer(symbol=symbol, interval=interval)

    def add_symbol_interval(self, symbol: str, interval: str) -> None:
        """运行时新增一个品种+周期的 K 线缓冲区并加载历史。"""
        key = f"{symbol}_{interval}"
        if key in self.buffers:
            return
        self.buffers[key] = KlineBuffer(symbol=symbol, interval=interval)
        if symbol not in self.symbols:
            self.symbols = [*list(self.symbols), symbol]
            self.market_structure[symbol] = MarketStructureData()
            self.liquidations[symbol] = LiquidationTracker()
            self._global_ls_ratio[symbol] = None
            self._top_ls_ratio[symbol] = None
            self._basis_pct[symbol] = None
            self._funding_trend[symbol] = None
        if interval not in self.intervals:
            self.intervals = [*list(self.intervals), interval]
        try:
            klines = self.client.get_klines(symbol, interval, limit=150)
            buf = self.buffers[key]
            for k in klines:
                buf.append(ts=int(k[0]), o=float(k[1]), h=float(k[2]), low=float(k[3]), c=float(k[4]), v=float(k[5]))
            logger.info("[热增] 加载 %s %s 历史 K 线: %d 条", symbol, interval, buf.size)
        except Exception as e:
            logger.warning("[热增] 加载 %s %s 历史失败: %s", symbol, interval, e)

    def on_kline_close(self, callback: Callable):
        """注册 K 线闭合回调"""
        self._on_kline_close_callbacks.append(callback)

    def load_history(self, limit: int = 150):
        """加载历史 K 线数据"""
        for symbol in self.symbols:
            for interval in self.intervals:
                key = f"{symbol}_{interval}"
                logger.info("加载历史K线: %s %s (limit=%d)", symbol, interval, limit)

                try:
                    klines = self.client.get_klines(symbol, interval, limit=limit)
                    buf = self.buffers[key]

                    for k in klines:
                        buf.append(
                            ts=int(k[0]),
                            o=float(k[1]),
                            h=float(k[2]),
                            low=float(k[3]),
                            c=float(k[4]),
                            v=float(k[5]),
                        )

                    logger.info("  加载完成: %d 根 K 线", buf.size)
                except Exception as e:
                    logger.error("加载历史K线失败 %s %s: %s", symbol, interval, e)

                time.sleep(0.2)

    def subscribe_realtime(self):
        """订阅实时 K 线流"""
        for symbol in self.symbols:
            for interval in self.intervals:
                key = f"{symbol}_{interval}"

                def make_handler(k: str, sym: str, intv: str):
                    def handler(data):
                        self._handle_kline(k, sym, intv, data)
                    return handler

                self.ws.subscribe_kline(symbol, interval, make_handler(key, symbol, interval))

        logger.info("实时 K 线订阅已注册")

    def _handle_kline(self, key: str, symbol: str, interval: str, data: dict):
        """处理实时 K 线数据"""
        try:
            k = data.get("k", {})
            if not k:
                return

            buf = self.buffers[key]
            buf.append(
                ts=int(k["t"]),
                o=float(k["o"]),
                h=float(k["h"]),
                low=float(k["l"]),
                c=float(k["c"]),
                v=float(k["v"]),
            )

            is_closed = k.get("x", False)
            if is_closed:
                logger.info("K线闭合: %s %s close=%.2f vol=%.2f", symbol, interval, float(k["c"]), float(k["v"]))
                for cb in self._on_kline_close_callbacks:
                    try:
                        cb(symbol, interval)
                    except Exception as e:
                        logger.error("K线闭合回调异常: %s", e)

        except Exception as e:
            logger.error("处理K线数据失败 %s: %s", key, e)

    def get_buffer(self, symbol: str, interval: str) -> KlineBuffer | None:
        """获取 K 线缓存"""
        return self.buffers.get(f"{symbol}_{interval}")

    def get_funding_rate(self, symbol: str) -> float | None:
        """获取最新资金费率"""
        try:
            rates = self._market_client.get_funding_rate(symbol, limit=1)
            if rates:
                return float(rates[-1].get("fundingRate", 0))
        except Exception as e:
            logger.error("获取资金费率失败 %s: %s", symbol, e)
        return None

    def get_long_short_ratio(self, symbol: str) -> float | None:
        """获取大户多空比（可与主网 market_client 拉取）"""
        try:
            data = self._market_client.get_long_short_ratio(symbol, period="4h", limit=1)
            if data and isinstance(data, list):
                return float(data[-1].get("longShortRatio", 1.0))
        except Exception:
            pass
        return None

    def get_current_price(self, symbol: str) -> float:
        """
        获取用于风控/止盈止损判断的「当前价」。

        顺序：**标记价**（与合约条件单、强平一致）→ **最新成交** → **最短周期 K 线收盘价**。
        避免重启后仅用陈旧大周期 K 线收盘价，导致与实盘价差过大、误判止损。
        """
        try:
            p = self.client.get_premium_index(symbol)
            if isinstance(p, dict):
                mp = float(p.get("markPrice", 0))
                if mp > 0:
                    return mp
        except Exception as e:
            logger.debug("get_premium_index %s: %s", symbol, e)

        try:
            ticker = self.client.get_ticker_price(symbol)
            if isinstance(ticker, dict):
                px = float(ticker.get("price", 0))
                if px > 0:
                    return px
        except Exception as e:
            logger.debug("get_ticker_price %s: %s", symbol, e)

        for interval in sorted(self.intervals, key=_interval_minutes):
            buf = self.get_buffer(symbol, interval)
            if buf and buf.closes:
                return buf.last_close

        return 0.0

    # ─── 市场结构数据 ─────────────────────────────────────────

    def fetch_market_structure(self, symbol: str):
        """拉取市场结构数据（主动买卖量 + 持仓量变化）"""
        ms = self.market_structure[symbol]
        try:
            taker = self._market_client.get_taker_buy_sell_volume(symbol, period="4h", limit=2)
            if taker and isinstance(taker, list) and len(taker) > 0:
                latest = taker[-1]
                buy_vol = float(latest.get("buyVol", 0))
                sell_vol = float(latest.get("sellVol", 0))
                ms.taker_buy_vol = buy_vol
                ms.taker_sell_vol = sell_vol
                ms.taker_buy_sell_ratio = buy_vol / sell_vol if sell_vol > 0 else 1.0
        except Exception:
            pass

        try:
            oi_hist = self._market_client.get_open_interest_hist(symbol, period="4h", limit=2)
            if oi_hist and isinstance(oi_hist, list) and len(oi_hist) >= 2:
                curr_oi = float(oi_hist[-1].get("sumOpenInterestValue", 0))
                prev_oi = float(oi_hist[-2].get("sumOpenInterestValue", 0))
                ms.open_interest = curr_oi
                ms.open_interest_change_pct = ((curr_oi - prev_oi) / prev_oi * 100) if prev_oi > 0 else 0.0
            elif oi_hist and len(oi_hist) == 1:
                ms.open_interest = float(oi_hist[-1].get("sumOpenInterestValue", 0))
                ms.open_interest_change_pct = 0.0
        except Exception:
            pass

        ms.updated_at = time.time()

    def fetch_sentiment_data(self, symbol: str):
        """拉取情绪数据（全局多空比 + 大户多空比）"""
        try:
            data = self._market_client.get_global_long_short_ratio(symbol, period="4h", limit=1)
            if data and isinstance(data, list) and len(data) > 0:
                self._global_ls_ratio[symbol] = float(data[-1].get("longShortRatio", 1.0))
        except Exception:
            pass

        try:
            data = self._market_client.get_top_long_short_account_ratio(symbol, period="4h", limit=1)
            if data and isinstance(data, list) and len(data) > 0:
                self._top_ls_ratio[symbol] = float(data[-1].get("longShortRatio", 1.0))
        except Exception:
            pass

    def fetch_fear_greed_index(self):
        """获取恐惧贪婪指数（每 10 分钟更新一次）"""
        if time.time() - self._fear_greed_updated < 600 and self._fear_greed_index is not None:
            return

        try:
            resp = requests.get("https://api.alternative.me/fng/?limit=1", timeout=5)
            if resp.status_code == 200:
                result = resp.json()
                data = result.get("data", [])
                if data:
                    self._fear_greed_index = int(data[0].get("value", 50))
                    self._fear_greed_updated = time.time()
                    logger.info("恐惧贪婪指数: %d (%s)", self._fear_greed_index, data[0].get("value_classification", ""))
        except Exception as e:
            logger.debug("获取恐惧贪婪指数失败: %s", e)

    def fetch_premium_and_funding_trend(self, symbol: str):
        """期现溢价(%) + 最近两期资金费率差（多头拥挤是否加剧）"""
        try:
            p = self._market_client.get_premium_index(symbol)
            if p:
                mark = float(p.get("markPrice", 0))
                idx = float(p.get("indexPrice", 0))
                if idx > 0:
                    self._basis_pct[symbol] = (mark - idx) / idx * 100.0
        except Exception:
            pass

        try:
            rates = self._market_client.get_funding_rate(symbol, limit=2)
            if rates and len(rates) >= 2:
                r0 = float(rates[-2].get("fundingRate", 0))
                r1 = float(rates[-1].get("fundingRate", 0))
                self._funding_trend[symbol] = r1 - r0
            elif rates and len(rates) == 1:
                self._funding_trend[symbol] = 0.0
        except Exception:
            pass

    def fetch_all_extra_data(self):
        """批量拉取所有增强数据"""
        self.fetch_fear_greed_index()
        for symbol in self.symbols:
            self.fetch_market_structure(symbol)
            self.fetch_sentiment_data(symbol)
            self.fetch_premium_and_funding_trend(symbol)
            time.sleep(0.1)

    def subscribe_liquidations(self):
        """订阅全市场清算流"""
        self.ws.subscribe_all_force_orders(self._on_force_order)
        logger.info("已订阅全市场清算流")

    def _on_force_order(self, data: dict):
        """处理强平事件"""
        try:
            order = data.get("o", data)
            symbol = order.get("s", "")
            side = order.get("S", "")
            qty = float(order.get("q", 0))
            price = float(order.get("p", 0))

            if symbol in self.liquidations:
                self.liquidations[symbol].add(side, qty, price)
                logger.debug("清算事件: %s %s qty=%.4f price=%.2f", symbol, side, qty, price)
        except Exception as e:
            logger.debug("处理清算事件失败: %s", e)

    # ─── 数据访问接口 ─────────────────────────────────────────

    def get_market_structure(self, symbol: str) -> MarketStructureData | None:
        return self.market_structure.get(symbol)

    def validate_extra_inputs(self, symbol: str) -> tuple[bool, str]:
        """
        结构(Structure)+情绪(Sentiment) 所需 API 数据必须齐全，否则不应产生交易方向信号。

        Returns:
            (True, "") 全部就绪
            (False, "原因说明") 缺项列表（中文）
        """
        missing: list[str] = []

        ms = self.market_structure.get(symbol)
        if not ms:
            missing.append("市场结构缓存缺失")
        else:
            if ms.taker_buy_sell_ratio is None:
                missing.append("主动买卖量比(taker)")
            if ms.open_interest_change_pct is None:
                missing.append("持仓量变化(OI)")

        if self.get_funding_rate(symbol) is None:
            missing.append("资金费率")
        if self.get_long_short_ratio(symbol) is None:
            missing.append("大户多空持仓比")
        if self.get_fear_greed_index() is None:
            missing.append("恐惧贪婪指数")
        if self.get_global_long_short_ratio(symbol) is None:
            missing.append("全局多空账户比")
        if self.get_top_long_short_ratio(symbol) is None:
            missing.append("大户多空账户比")
        if self.get_basis_pct(symbol) is None:
            missing.append("期现溢价(标记价/指数价)")
        if self.get_funding_trend(symbol) is None:
            missing.append("资金费率环比变化")

        if missing:
            return False, "缺少: " + "；".join(missing)
        return True, ""

    def get_liquidation_asymmetry(self, symbol: str) -> float:
        tracker = self.liquidations.get(symbol)
        return tracker.asymmetry if tracker else 0.0

    def get_fear_greed_index(self) -> int | None:
        return self._fear_greed_index

    def get_global_long_short_ratio(self, symbol: str) -> float | None:
        return self._global_ls_ratio.get(symbol)

    def get_top_long_short_ratio(self, symbol: str) -> float | None:
        return self._top_ls_ratio.get(symbol)

    def get_basis_pct(self, symbol: str) -> float | None:
        """(标记价-指数价)/指数价*100，永续相对现货的溢价%"""
        return self._basis_pct.get(symbol)

    def get_funding_trend(self, symbol: str) -> float | None:
        """最近两期资金费率之差，正表示费率上行（多头付费加剧）"""
        return self._funding_trend.get(symbol)
