"""
仓位管理

核心原则: 基于 ATR 动态计算仓位，单笔风险不超过总资金的 1%
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)


def _get_precision(symbol: str) -> dict[str, int]:
    """从 binance.utils 获取交易所精度，避免硬编码。"""
    try:
        from binance.utils import get_precision
        return get_precision(symbol)
    except Exception:
        return {"price": 2, "qty": 3}


SYMBOL_CONFIG = {
    "BTCUSDT": {"max_leverage": 5, "max_allocation": 0.40, "price_precision": 2, "qty_precision": 3},
    "ETHUSDT": {"max_leverage": 5, "max_allocation": 0.35, "price_precision": 2, "qty_precision": 3},
    "SOLUSDT": {"max_leverage": 3, "max_allocation": 0.25, "price_precision": 2, "qty_precision": 0},
}


@dataclass
class PositionPlan:
    """仓位计划"""
    symbol: str
    direction: str
    entry_price: float
    stop_loss_price: float
    take_profit_price: float
    quantity: float
    leverage: int
    margin_required: float
    risk_amount: float
    risk_reward_ratio: float
    tp1_close_fraction: float = 0.5
    # 补仓后：补仓数量在「补仓成交价」上的首段止盈（与 take_profit_price 主目标并存；无补仓时为 0/None）
    take_profit_leg_price: float | None = None
    tp_leg_quantity: float = 0.0
    # 多档止盈计划（非空时由 StopLossManager.create_stop_multi 解析所有档位价格）
    tp_plan: object | None = None

    def __str__(self) -> str:
        leg = ""
        if self.tp_leg_quantity > 0 and self.take_profit_leg_price is not None:
            leg = f" 补仓止盈={self.take_profit_leg_price:.2f}×{self.tp_leg_quantity:g}"
        return (
            f"PositionPlan({self.symbol} {self.direction} | "
            f"入场={self.entry_price:.2f} 止损={self.stop_loss_price:.2f} "
            f"止盈={self.take_profit_price:.2f}{leg} | "
            f"数量={self.quantity} 杠杆={self.leverage}x | "
            f"保证金={self.margin_required:.2f}U 风险={self.risk_amount:.2f}U "
            f"盈亏比=1:{self.risk_reward_ratio:.1f})"
        )


class PositionSizer:
    """仓位计算器"""

    def __init__(
        self,
        total_capital: float = 1000.0,
        risk_per_trade: float = 0.01,
        max_positions: int = 2,
        max_total_allocation: float = 0.30,
        leverage_max: int | None = None,
    ):
        self.total_capital = total_capital
        self.risk_per_trade = risk_per_trade
        self.max_positions = max_positions
        self.max_total_allocation = max_total_allocation
        self.leverage_max = leverage_max
        self.current_positions: dict[str, float] = {}

    def update_capital(self, capital: float):
        self.total_capital = capital

    def add_position(self, symbol: str, margin: float):
        self.current_positions[symbol] = margin

    def remove_position(self, symbol: str):
        self.current_positions.pop(symbol, None)

    def replace_position_margin(self, symbol: str, margin: float):
        """补仓后更新该品种占用的保证金（总额）。"""
        self.current_positions[symbol] = margin

    @property
    def position_count(self) -> int:
        return len(self.current_positions)

    @property
    def total_margin_used(self) -> float:
        return sum(self.current_positions.values())

    def can_open_position(self, symbol: str) -> bool:
        """是否允许开新仓"""
        if self.position_count >= self.max_positions:
            logger.warning("已达最大持仓数 %d，不允许开仓", self.max_positions)
            return False

        if symbol in self.current_positions:
            logger.warning("%s 已有持仓，不允许重复开仓", symbol)
            return False

        max_margin = self.total_capital * self.max_total_allocation
        if self.total_margin_used >= max_margin:
            logger.warning("总保证金已达上限 %.2fU", max_margin)
            return False

        return True

    def calculate(
        self,
        symbol: str,
        direction: str,
        entry_price: float,
        atr_value: float,
        atr_multiplier: float = 2.0,
        tp_ratio: float = 1.5,
        is_strong_signal: bool = False,
        tp1_close_fraction: float = 0.5,
        min_order_notional_usdt: float = 0.0,
        fee_assume_round_trip_pct: float = 0.001,
        min_tp1_profit_fee_mult: float = 4.0,
        max_risk_pct_of_capital: float | None = None,
        max_risk_usdt_per_trade: float | None = None,
        risk_multiplier: float = 1.0,
    ) -> PositionPlan | None:
        """
        计算仓位

        Args:
            symbol: 交易对
            direction: "LONG" / "SHORT"
            entry_price: 入场价格
            atr_value: ATR(14) 值
            atr_multiplier: 止损倍数（默认 2x ATR）
            tp_ratio: 盈亏比（默认 1:1.5）
            is_strong_signal: 强信号时风险可提升到 1.5%
        """
        if not self.can_open_position(symbol):
            return None

        prec = _get_precision(symbol)

        stop_distance = atr_value * atr_multiplier
        stop_pct = stop_distance / entry_price

        risk_rate = self.risk_per_trade * 1.5 if is_strong_signal else self.risk_per_trade
        rm = max(0.75, min(float(risk_multiplier), 1.5))
        max_risk = self.total_capital * risk_rate * rm
        if max_risk_pct_of_capital is not None and max_risk_pct_of_capital > 0:
            cap_pct = self.total_capital * max_risk_pct_of_capital
            if max_risk > cap_pct:
                logger.info(
                    "%s 单笔风险 %.2fU 超过上限 %.2fU (%.2f%% 本金)，已收紧",
                    symbol, max_risk, cap_pct, max_risk_pct_of_capital * 100,
                )
                max_risk = cap_pct
        if max_risk_usdt_per_trade is not None and max_risk_usdt_per_trade > 0:
            if max_risk > max_risk_usdt_per_trade:
                logger.info(
                    "%s 单笔风险 %.2fU 超过绝对上限 %.2fU，已收紧",
                    symbol, max_risk, max_risk_usdt_per_trade,
                )
                max_risk = min(max_risk, max_risk_usdt_per_trade)

        if direction == "LONG":
            stop_loss = entry_price - stop_distance
            take_profit = entry_price + stop_distance * tp_ratio
        else:
            stop_loss = entry_price + stop_distance
            take_profit = entry_price - stop_distance * tp_ratio

        notional = max_risk / stop_pct
        quantity = notional / entry_price

        max_lev = self.leverage_max or 5
        alloc = self.max_total_allocation
        leverage = int(notional / (self.total_capital * alloc)) + 1
        leverage = max(1, min(leverage, max_lev))

        margin_required = notional / leverage

        remaining_capacity = (
            self.total_capital * self.max_total_allocation - self.total_margin_used
        )
        if margin_required > remaining_capacity:
            margin_required = remaining_capacity
            notional = margin_required * leverage
            quantity = notional / entry_price

        qty_prec = prec["qty"]
        if qty_prec == 0:
            quantity = int(quantity)
        else:
            quantity = round(quantity, qty_prec)

        if quantity <= 0:
            logger.warning("%s 计算数量为 0，跳过", symbol)
            return None

        actual_notional = quantity * entry_price
        actual_margin = actual_notional / leverage
        actual_risk = quantity * stop_distance

        frac = min(max(tp1_close_fraction, 0.01), 1.0)

        plan = PositionPlan(
            symbol=symbol,
            direction=direction,
            entry_price=round(entry_price, prec["price"]),
            stop_loss_price=round(stop_loss, prec["price"]),
            take_profit_price=round(take_profit, prec["price"]),
            quantity=quantity,
            leverage=leverage,
            margin_required=round(actual_margin, 2),
            risk_amount=round(actual_risk, 2),
            risk_reward_ratio=tp_ratio,
            tp1_close_fraction=frac,
        )

        notional_usdt = plan.quantity * plan.entry_price
        if min_order_notional_usdt > 0 and notional_usdt < min_order_notional_usdt:
            logger.warning(
                "%s 名义 %.2fU < 策略最小名义 %.2fU（单笔风险上限下仓位过小），跳过开仓",
                symbol, notional_usdt, min_order_notional_usdt,
            )
            return None

        tp1_move = abs(plan.take_profit_price - plan.entry_price)
        tp1_gross = frac * plan.quantity * tp1_move
        fee_est = notional_usdt * fee_assume_round_trip_pct
        if min_tp1_profit_fee_mult > 0 and fee_est > 0 and tp1_gross < fee_est * min_tp1_profit_fee_mult:
            logger.warning(
                "%s 预期 TP1 毛利 %.4fU < %.1f×预估手续费 %.4fU（名义 %.2fU），跳过开仓",
                symbol, tp1_gross, min_tp1_profit_fee_mult, fee_est, notional_usdt,
            )
            return None

        logger.info("仓位计划: %s", plan)
        return plan


def position_plan_from_exchange(
    symbol: str,
    direction: str,
    entry_price: float,
    quantity: float,
    leverage: int,
    atr_value: float,
    atr_multiplier: float,
    tp_ratio: float,
    tp1_close_fraction: float,
) -> PositionPlan:
    """
    根据交易所当前持仓数量与入场价，补算 SL/TP（用于对账采纳孤儿持仓）。
    不经过风险公式重算数量，quantity 与交易所一致。
    """
    prec = _get_precision(symbol)
    stop_distance = float(atr_value) * float(atr_multiplier)
    ep = max(float(entry_price), 1e-9)
    pe = int(prec.get("price", 2))
    tick = float(10 ** (-pe)) if pe > 0 else 0.01
    min_dist = max(tick * 2.0, ep * 1.5e-5)
    if stop_distance < min_dist:
        logger.info(
            "%s 采纳/对账: 止损距离 %.6f 过小 → %.6f（避免 SL 与入场过近、重启误判）",
            symbol,
            stop_distance,
            min_dist,
        )
        stop_distance = min_dist
    if direction == "LONG":
        stop_loss = entry_price - stop_distance
        take_profit = entry_price + stop_distance * tp_ratio
    else:
        stop_loss = entry_price + stop_distance
        take_profit = entry_price - stop_distance * tp_ratio

    qty_prec = prec["qty"]
    if qty_prec == 0:
        quantity = float(round(quantity))
    else:
        quantity = round(quantity, qty_prec)

    notional = quantity * entry_price
    margin_required = notional / max(1, leverage)
    risk_amt = quantity * stop_distance

    return PositionPlan(
        symbol=symbol,
        direction=direction,
        entry_price=round(entry_price, prec["price"]),
        stop_loss_price=round(stop_loss, prec["price"]),
        take_profit_price=round(take_profit, prec["price"]),
        quantity=quantity,
        leverage=leverage,
        margin_required=round(margin_required, 2),
        risk_amount=round(risk_amt, 2),
        risk_reward_ratio=tp_ratio,
        tp1_close_fraction=min(max(tp1_close_fraction, 0.01), 1.0),
        take_profit_leg_price=None,
        tp_leg_quantity=0.0,
    )
