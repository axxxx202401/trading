"""
安全守卫

每日亏损限额 / 连续亏损冷静 / 极端行情保护 / 交易次数限制
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


@dataclass
class TradeRecord:
    """交易记录（用于风控统计）"""
    symbol: str
    direction: str
    pnl: float
    timestamp: float
    is_win: bool
    counts_for_daily_limit: bool = True


class RiskGuard:
    """风控安全守卫（含回撤动态缩仓与连续亏损指数退避）"""

    def __init__(
        self,
        total_capital: float = 1000.0,
        daily_loss_limit: float = 0.05,
        max_consecutive_losses: int = 3,
        cooldown_seconds: int = 7200,
        max_daily_trades: int = 10,
        extreme_move_threshold: float = 0.05,
        extreme_move_window: int = 300,
        max_daily_loss_usdt: float | None = None,
        # 回撤缩仓：浮动权益回撤超过阈值时按比例缩小仓位
        drawdown_scale_enabled: bool = True,
        drawdown_threshold_pct: float = 3.0,
        drawdown_max_scale: float = 0.3,
        # 连续亏损指数退避：每多一笔连亏，risk_multiplier 按指数衰减
        consecutive_loss_decay: float = 0.7,
    ):
        self.total_capital = total_capital
        self.daily_loss_limit = daily_loss_limit
        self.max_daily_loss_usdt = max_daily_loss_usdt
        self.max_consecutive_losses = max_consecutive_losses
        self.cooldown_seconds = cooldown_seconds
        self.max_daily_trades = max_daily_trades
        self.extreme_move_threshold = extreme_move_threshold
        self.extreme_move_window = extreme_move_window
        self.drawdown_scale_enabled = drawdown_scale_enabled
        self.drawdown_threshold_pct = drawdown_threshold_pct
        self.drawdown_max_scale = drawdown_max_scale
        self.consecutive_loss_decay = consecutive_loss_decay

        self._today_trades: list[TradeRecord] = []
        self._today_pnl: float = 0.0
        self._consecutive_losses: int = 0
        self._cooldown_until: float = 0.0
        self._last_date: str = ""
        self._price_history: dict[str, list[tuple]] = {}
        self._peak_equity: float = total_capital
        self._current_equity: float = total_capital

    def _reset_daily(self):
        """每日重置"""
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if today != self._last_date:
            self._today_trades = []
            self._today_pnl = 0.0
            self._last_date = today
            logger.info("每日风控计数器已重置: %s", today)

    def record_trade(
        self,
        symbol: str,
        direction: str,
        pnl: float,
        counts_for_daily_limit: bool = True,
    ):
        """
        记录一笔已实现盈亏。

        counts_for_daily_limit: 分批止盈时首段平仓应设为 False，避免同一笔仓位占用多次日交易额度。
        """
        self._reset_daily()

        is_win = pnl > 0
        record = TradeRecord(
            symbol=symbol, direction=direction,
            pnl=pnl, timestamp=time.time(), is_win=is_win,
            counts_for_daily_limit=counts_for_daily_limit,
        )
        self._today_trades.append(record)
        self._today_pnl += pnl

        if is_win:
            self._consecutive_losses = 0
        else:
            self._consecutive_losses += 1

            if self._consecutive_losses >= self.max_consecutive_losses:
                self._cooldown_until = time.time() + self.cooldown_seconds
                logger.warning(
                    "连续亏损 %d 笔，进入冷静期 %d 秒",
                    self._consecutive_losses, self.cooldown_seconds,
                )

        self._current_equity += pnl
        if self._current_equity > self._peak_equity:
            self._peak_equity = self._current_equity

        logger.info(
            "交易记录: %s %s PnL=%.2fU | 今日PnL=%.2fU | 连续亏损=%d | 计次=%s | eq=%.2f peak=%.2f",
            symbol, direction, pnl, self._today_pnl, self._consecutive_losses,
            counts_for_daily_limit, self._current_equity, self._peak_equity,
        )

    def update_equity(self, equity: float) -> None:
        """外部传入实时权益（含浮动盈亏），更新峰值。"""
        self._current_equity = equity
        if equity > self._peak_equity:
            self._peak_equity = equity

    @property
    def drawdown_pct(self) -> float:
        """当前回撤百分比（相对峰值）。"""
        if self._peak_equity <= 0:
            return 0.0
        return max(0.0, (self._peak_equity - self._current_equity) / self._peak_equity * 100)

    @property
    def risk_multiplier(self) -> float:
        """综合缩仓系数 (0, 1]：回撤缩仓 × 连续亏损衰减。"""
        mult = 1.0

        if self.drawdown_scale_enabled and self.drawdown_pct > self.drawdown_threshold_pct:
            excess = self.drawdown_pct - self.drawdown_threshold_pct
            scale = max(self.drawdown_max_scale, 1.0 - excess / 10.0)
            mult *= scale
            logger.debug(
                "回撤缩仓: dd=%.2f%% threshold=%.2f%% scale=%.2f",
                self.drawdown_pct, self.drawdown_threshold_pct, scale,
            )

        if self._consecutive_losses > 0:
            decay = self.consecutive_loss_decay ** self._consecutive_losses
            mult *= max(decay, 0.2)
            logger.debug(
                "连续亏损退避: losses=%d decay=%.3f",
                self._consecutive_losses, decay,
            )

        return round(max(mult, 0.1), 4)

    def update_price(self, symbol: str, price: float):
        """更新价格（用于极端行情检测）"""
        now = time.time()
        if symbol not in self._price_history:
            self._price_history[symbol] = []

        self._price_history[symbol].append((now, price))

        cutoff = now - self.extreme_move_window
        self._price_history[symbol] = [
            (t, p) for t, p in self._price_history[symbol] if t >= cutoff
        ]

    def can_trade(self) -> tuple[bool, str]:
        """
        综合检查是否允许交易

        Returns:
            (允许交易, 原因)
        """
        self._reset_daily()

        max_loss = self.total_capital * self.daily_loss_limit
        if self.max_daily_loss_usdt is not None and self.max_daily_loss_usdt > 0:
            max_loss = min(max_loss, self.max_daily_loss_usdt)
        if self._today_pnl <= -max_loss:
            return False, f"今日亏损已达限额 {self._today_pnl:.2f}U >= {max_loss:.2f}U"

        if time.time() < self._cooldown_until:
            remaining = int(self._cooldown_until - time.time())
            return False, f"冷静期中，剩余 {remaining} 秒"

        counted = sum(1 for t in self._today_trades if t.counts_for_daily_limit)
        if counted >= self.max_daily_trades:
            return False, f"今日交易次数已达上限 {self.max_daily_trades}"

        return True, "允许交易"

    def check_extreme_move(self, symbol: str) -> bool:
        """
        检查是否出现极端行情

        Returns:
            True = 极端行情，应暂停开仓
        """
        history = self._price_history.get(symbol, [])
        if len(history) < 2:
            return False

        oldest_price = history[0][1]
        newest_price = history[-1][1]
        change = abs(newest_price - oldest_price) / oldest_price

        if change > self.extreme_move_threshold:
            logger.warning(
                "%s 极端行情! %d秒内波动 %.2f%%",
                symbol, self.extreme_move_window, change * 100,
            )
            return True

        return False

    @property
    def today_pnl(self) -> float:
        self._reset_daily()
        return self._today_pnl

    @property
    def today_trade_count(self) -> int:
        self._reset_daily()
        return len(self._today_trades)

    def status(self) -> dict:
        self._reset_daily()
        max_loss = self.total_capital * self.daily_loss_limit
        if self.max_daily_loss_usdt is not None and self.max_daily_loss_usdt > 0:
            max_loss = min(max_loss, self.max_daily_loss_usdt)
        return {
            "today_pnl": round(self._today_pnl, 2),
            "today_trades": sum(1 for t in self._today_trades if t.counts_for_daily_limit),
            "today_trades_all_legs": len(self._today_trades),
            "consecutive_losses": self._consecutive_losses,
            "daily_loss_limit": round(max_loss, 2),
            "in_cooldown": time.time() < self._cooldown_until,
            "can_trade": self.can_trade()[0],
            "drawdown_pct": round(self.drawdown_pct, 2),
            "risk_multiplier": self.risk_multiplier,
            "peak_equity": round(self._peak_equity, 2),
            "current_equity": round(self._current_equity, 2),
        }
