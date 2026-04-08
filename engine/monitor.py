"""
持仓监控

负责:
- 实时监控持仓状态
- 检查止损止盈触发
- 移动止损更新
- 日志记录
"""
from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import datetime, timezone

from utils_pos_key import sym_from_key

from binance.client import BinanceClient
from engine.data_feed import DataFeed
from engine.executor import OrderExecutor
from indicators.trend import atr
from risk.stop_loss import StopLossManager

logger = logging.getLogger(__name__)


class PositionMonitor:
    """持仓监控器"""

    def __init__(
        self,
        client: BinanceClient,
        executor: OrderExecutor,
        stop_manager: StopLossManager,
        data_feed: DataFeed,
        main_interval: str = "4h",
        on_position_closed: Callable[[str], None] | None = None,
    ):
        self.client = client
        self.executor = executor
        self.stop_manager = stop_manager
        self.data_feed = data_feed
        self.main_interval = main_interval
        self.on_position_closed = on_position_closed

        self._trade_log: list[dict] = []

    def check_positions(self):
        """检查所有活跃持仓的止损止盈状态（每次扫描调用）。"""
        for pk in list(self.executor.active_position_keys):
            symbol = sym_from_key(pk)
            try:
                if self.executor.sync_if_flat_on_exchange(pk):
                    self._notify_closed(pk)
                    continue

                self.executor.ensure_sl_tp_orders(pk)
                price = self.data_feed.get_current_price(symbol)
                if price <= 0:
                    continue

                buf = self.data_feed.get_buffer(symbol, self.main_interval)
                if not buf or buf.size < 15:
                    continue

                atr_val = atr(buf.highs, buf.lows, buf.closes, 14)
                if atr_val is None:
                    continue

                action = self.stop_manager.check(pk, price, atr_val)

                if action == "STOP_LOSS":
                    self.executor.close_position(pk, reason="止损触发")
                    self._log_trade(pk, "STOP_LOSS", price)
                    self._notify_closed(pk)

                elif action and action.startswith("TAKE_PROFIT_"):
                    self._handle_take_profit(pk, action, price, atr_val)

                elif action == "TRAILING_STOP":
                    self.executor.close_position(pk, reason="移动止损触发")
                    self._log_trade(pk, "TRAILING_STOP", price)
                    self._notify_closed(pk)

            except Exception as e:
                logger.error("监控持仓异常 %s: %s", pk, e)

    def _handle_take_profit(self, pk: str, action: str, price: float, atr_val: float) -> None:
        """处理多档止盈事件。``pk`` 为 pos_key。"""
        state = self.stop_manager.get_state(pk)
        if not state:
            return
        symbol = sym_from_key(pk)

        tier_str = action.replace("TAKE_PROFIT_", "")
        try:
            tier_n = int(tier_str)
        except ValueError:
            tier_n = 1

        if state.is_multi_tier:
            tier_idx = tier_n - 1
            close_qty = state.tier_close_qty(tier_idx)
            self.executor.close_partial(
                pk, close_qty,
                reason=f"止盈{tier_n}触发(多档)",
            )
            self.client.cancel_all_orders(symbol)

            if pk not in self.executor._active_orders:
                self._log_trade(pk, f"{action}_FULL", price)
                self._notify_closed(pk)
            else:
                self.executor.advance_tp_tier(pk)
                self._log_trade(pk, action, price)
        else:
            close_qty = state.tp1_quantity
            self.executor.close_partial(
                pk, close_qty,
                reason=f"止盈1触发({state.tp1_fraction:.0%})",
            )
            self.client.cancel_all_orders(symbol)
            if pk not in self.executor._active_orders:
                self._log_trade(pk, "TAKE_PROFIT_1_FULL", price)
                self._notify_closed(pk)
            else:
                self._update_stop_order(symbol, state.stop_loss)
                self._log_trade(pk, "TAKE_PROFIT_1", price)

    def check_timeout(self, max_hold_minutes: int | None):
        """检查持仓是否超时，超时则强制平仓"""
        if max_hold_minutes is None:
            return

        now = time.time()
        for pk in list(self.executor.active_position_keys):
            info = self.executor._active_orders.get(pk)
            if not info:
                continue
            hold_minutes = (now - info["open_time"]) / 60
            if hold_minutes >= max_hold_minutes:
                symbol = sym_from_key(pk)
                logger.warning(
                    "%s 持仓超时 %.0f分 (上限%d分)，强制平仓",
                    pk, hold_minutes, max_hold_minutes,
                )
                self.executor.close_position(pk, reason=f"超时平仓({hold_minutes:.0f}分)")
                self._log_trade(pk, "TIMEOUT", self.data_feed.get_current_price(symbol))
                self._notify_closed(pk)

    def _update_stop_order(self, symbol: str, new_stop_price: float):
        """更新止损单到保本价"""
        try:
            self.client.cancel_all_orders(symbol)

            state = self.stop_manager.get_state(symbol)
            if not state:
                return

            side = "SELL" if state.direction == "LONG" else "BUY"
            self.client.place_stop_loss(
                symbol,
                side,
                new_stop_price,
                close_position=True,
                position_side=self.client.ps_for_direction(state.direction),
            )
            logger.info("止损单已更新至保本价: %s %.2f", symbol, new_stop_price)

        except Exception as e:
            logger.error("更新止损单失败 %s: %s", symbol, e)

    def _notify_closed(self, symbol: str):
        if self.on_position_closed and not self.executor.has_position(symbol):
            self.on_position_closed(symbol)

    def _log_trade(self, symbol: str, action: str, price: float):
        """记录交易日志"""
        record = {
            "time": datetime.now(timezone.utc).isoformat(),
            "symbol": symbol,
            "action": action,
            "price": price,
        }
        self._trade_log.append(record)
        logger.info("交易日志: %s", record)

    def get_portfolio_status(self) -> dict:
        """获取投资组合状态"""
        status = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "positions": [],
            "total_unrealized_pnl": 0.0,
        }

        try:
            all_positions = self.client.get_positions()
            for pos in all_positions:
                amt = float(pos.get("positionAmt", 0))
                if amt == 0:
                    continue

                ps = pos.get("positionSide", "BOTH")
                if ps == "LONG":
                    side_lbl = "LONG"
                elif ps == "SHORT":
                    side_lbl = "SHORT"
                else:
                    side_lbl = "LONG" if amt > 0 else "SHORT"

                pnl = float(pos.get("unRealizedProfit", 0))
                status["positions"].append({
                    "symbol": pos["symbol"],
                    "side": side_lbl,
                    "quantity": abs(amt),
                    "entry_price": float(pos.get("entryPrice", 0)),
                    "mark_price": float(pos.get("markPrice", 0)),
                    "unrealized_pnl": pnl,
                    "leverage": pos.get("leverage", "?"),
                })
                status["total_unrealized_pnl"] += pnl

        except Exception as e:
            logger.error("获取持仓状态失败: %s", e)

        return status

    def print_status(self):
        """输出当前持仓摘要（写入 logger，便于 trading.log 落盘）"""
        status = self.get_portfolio_status()
        logger.info("──────── 投资组合状态 %s ────────", status["timestamp"])

        if not status["positions"]:
            logger.info("  [monitor] 无持仓")
        else:
            for p in status["positions"]:
                logger.info(
                    "  [monitor] %s %s qty=%.4f entry=%.2f mark=%.2f PnL=%+.2fU (%sx)",
                    p["symbol"],
                    p["side"],
                    p["quantity"],
                    p["entry_price"],
                    p["mark_price"],
                    p["unrealized_pnl"],
                    p["leverage"],
                )

        logger.info("  [monitor] 未实现 PnL 合计: %+.2f USDT", status["total_unrealized_pnl"])

    @property
    def trade_log(self) -> list[dict]:
        return self._trade_log
