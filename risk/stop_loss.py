"""
止损止盈管理 — 支持自适应 N 档梯度止盈 + ATR 移动止损。

兼容两种模式：
  1. **旧模式**（tp_tiers=None）：TP1/TP2+trailing，与 v1 行为一致。
  2. **多档模式**（tp_tiers 非空）：由 ``TPPlan`` 驱动的 1~5 档 TP 梯度。

``check()`` 统一返回 ``"STOP_LOSS"`` / ``"TAKE_PROFIT_N"`` (N≥1) / ``"TRAILING_STOP"``。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

from utils.pos_key import pos_key

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 多档 TP 的单档状态
# ---------------------------------------------------------------------------

@dataclass
class TPTierState:
    """一档止盈的运行时状态（价格已解析为绝对值）。"""
    price: float                # 触发价格 (LONG: >=, SHORT: <=)
    close_pct: float            # 占总仓位比例
    move_sl_breakeven: bool     # 触发后 SL→保本
    start_trail: bool           # 触发后启动/更新移动止损
    trail_atr_mult: float       # 移动止损 ATR 倍数
    ratio: float = 1.0          # 相对 SL 距离的倍数（与 TPPlan.levels[].ratio 一致，补仓后重算价用）
    hit: bool = False


# ---------------------------------------------------------------------------
# 止损状态（兼容旧模式 + 多档模式）
# ---------------------------------------------------------------------------

@dataclass
class StopState:
    """止损/止盈运行时状态。"""
    symbol: str
    direction: str
    entry_price: float
    stop_loss: float
    original_stop_loss: float

    # --- 旧模式字段（tp_tiers 为空时使用） ---
    take_profit_1: float
    take_profit_2: float | None = None
    trailing_stop: float | None = None
    tp1_hit: bool = False
    quantity_total: float = 0.0
    quantity_remaining: float = 0.0
    tp1_fraction: float = 0.5

    # --- 多档模式字段 ---
    tp_tiers: list[TPTierState] = field(default_factory=list)
    current_tier_idx: int = 0
    trailing_atr_mult: float = 1.0

    @property
    def is_multi_tier(self) -> bool:
        return len(self.tp_tiers) > 0

    @property
    def tp1_quantity(self) -> float:
        if self.is_multi_tier and self.tp_tiers:
            return self.quantity_total * self.tp_tiers[0].close_pct
        return self.quantity_total * self.tp1_fraction

    @property
    def tp2_quantity(self) -> float:
        return self.quantity_remaining

    def tier_close_qty(self, tier_idx: int) -> float:
        """第 tier_idx 档应平仓量。"""
        if not self.tp_tiers or tier_idx >= len(self.tp_tiers):
            return self.quantity_remaining
        return self.quantity_total * self.tp_tiers[tier_idx].close_pct

    @property
    def next_tier(self) -> TPTierState | None:
        if not self.tp_tiers or self.current_tier_idx >= len(self.tp_tiers):
            return None
        return self.tp_tiers[self.current_tier_idx]

    @property
    def next_tp_price(self) -> float | None:
        """下一档 TP 触发价，用于交易所挂单。"""
        t = self.next_tier
        return t.price if t else None


# ---------------------------------------------------------------------------
# 止损止盈管理器
# ---------------------------------------------------------------------------

class StopLossManager:
    """止损止盈管理器 — 同时管理旧模式与多档模式。"""

    def __init__(self, trailing_atr_multiplier: float = 1.0):
        self.trailing_atr_multiplier = trailing_atr_multiplier
        self.stops: dict[str, StopState] = {}

    # ---------------------------------------------------------------
    # 创建（旧模式）
    # ---------------------------------------------------------------

    def create_stop(
        self,
        symbol: str,
        direction: str,
        entry_price: float,
        stop_loss: float,
        take_profit: float,
        quantity: float,
        atr_value: float,
        tp1_fraction: float = 0.5,
    ) -> StopState:
        """旧模式 — 与 v1 行为一致。"""
        frac = min(max(tp1_fraction, 0.01), 1.0)
        state = StopState(
            symbol=symbol,
            direction=direction,
            entry_price=entry_price,
            stop_loss=stop_loss,
            original_stop_loss=stop_loss,
            take_profit_1=take_profit,
            take_profit_2=None,
            trailing_stop=None,
            quantity_total=quantity,
            quantity_remaining=quantity,
            tp1_fraction=frac,
        )
        self.stops[pos_key(symbol, direction)] = state
        logger.info(
            "创建止损: %s %s 入场=%.2f 止损=%.2f 止盈1=%.2f",
            symbol, direction, entry_price, stop_loss, take_profit,
        )
        return state

    # ---------------------------------------------------------------
    # 创建（多档模式）
    # ---------------------------------------------------------------

    def create_stop_multi(
        self,
        symbol: str,
        direction: str,
        entry_price: float,
        stop_loss: float,
        quantity: float,
        atr_value: float,
        tp_plan: object,
    ) -> StopState:
        """
        多档模式 — 由 ``TPPlan`` 驱动。

        ``tp_plan.levels`` 中的 ``ratio`` 会被解析为绝对价格：
          LONG: entry + stop_distance × ratio
          SHORT: entry - stop_distance × ratio
        """
        from strategy.dynamic_tp import TPPlan

        if not isinstance(tp_plan, TPPlan) or not tp_plan.levels:
            return self.create_stop(
                symbol, direction, entry_price, stop_loss,
                entry_price, quantity, atr_value, 0.5,
            )

        stop_distance = abs(entry_price - stop_loss)
        tiers: list[TPTierState] = []
        for lv in tp_plan.levels:
            if direction == "LONG":
                price = entry_price + stop_distance * lv.ratio
            else:
                price = entry_price - stop_distance * lv.ratio
            tiers.append(TPTierState(
                price=round(price, 8),
                close_pct=lv.close_pct,
                move_sl_breakeven=lv.move_sl_breakeven,
                start_trail=lv.start_trail,
                trail_atr_mult=lv.trail_atr_mult,
                ratio=float(lv.ratio),
            ))

        first_tp = tiers[0].price if tiers else entry_price

        state = StopState(
            symbol=symbol,
            direction=direction,
            entry_price=entry_price,
            stop_loss=stop_loss,
            original_stop_loss=stop_loss,
            take_profit_1=first_tp,
            trailing_stop=None,
            quantity_total=quantity,
            quantity_remaining=quantity,
            tp1_fraction=tiers[0].close_pct if tiers else 0.5,
            tp_tiers=tiers,
            current_tier_idx=0,
            trailing_atr_mult=self.trailing_atr_multiplier,
        )
        self.stops[pos_key(symbol, direction)] = state

        tier_summary = " | ".join(
            f"TP{i+1}={t.price:.2f}({t.close_pct:.0%})" for i, t in enumerate(tiers)
        )
        logger.info(
            "创建多档止损: %s %s 入场=%.2f 止损=%.2f | %s",
            symbol, direction, entry_price, stop_loss, tier_summary,
        )
        return state

    # ---------------------------------------------------------------
    # 补仓后更新
    # ---------------------------------------------------------------

    def scale_in_update(
        self,
        pk: str,
        entry_price: float,
        stop_loss: float,
        take_profit: float,
        quantity_total: float,
        tp1_fraction: float,
    ) -> bool:
        """补仓后更新均价与 SL/TP 档位。多档模式下重算所有档位价格。
        ``pk`` 为 pos_key（如 ``BTCUSDT:LONG``）。
        """
        state = self.stops.get(pk)
        if not state:
            return False
        if not state.is_multi_tier and state.tp1_hit:
            return False

        frac = min(max(tp1_fraction, 0.01), 1.0)
        state.entry_price = entry_price
        state.stop_loss = stop_loss
        state.original_stop_loss = stop_loss
        state.take_profit_1 = take_profit
        state.quantity_total = quantity_total
        state.quantity_remaining = quantity_total
        state.tp1_fraction = frac
        state.trailing_stop = None

        if state.is_multi_tier:
            stop_distance = abs(entry_price - stop_loss)
            for tier in state.tp_tiers:
                tier.hit = False
                r = max(0.02, float(getattr(tier, "ratio", 1.0)))
                if state.direction == "LONG":
                    tier.price = round(entry_price + stop_distance * r, 8)
                else:
                    tier.price = round(entry_price - stop_distance * r, 8)
            state.current_tier_idx = 0
            logger.info(
                "补仓后更新多档止损: %s 新均价=%.2f 止损=%.2f qty=%.4f tiers=%d",
                pk, entry_price, stop_loss, quantity_total, len(state.tp_tiers),
            )
        else:
            logger.info(
                "补仓后更新止损状态: %s 新均价=%.2f 止损=%.2f 止盈1=%.2f qty=%.4f",
                pk, entry_price, stop_loss, take_profit, quantity_total,
            )
        return True

    def scale_in_update_multi(
        self,
        pk: str,
        entry_price: float,
        stop_loss: float,
        quantity_total: float,
        tp_plan: object,
    ) -> bool:
        """补仓后用新的 TPPlan 重建多档止盈。``pk`` 为 pos_key。"""
        from strategy.dynamic_tp import TPPlan

        state = self.stops.get(pk)
        if not state:
            return False
        if not isinstance(tp_plan, TPPlan) or not tp_plan.levels:
            return self.scale_in_update(
                pk, entry_price, stop_loss, entry_price, quantity_total, 0.5,
            )

        stop_distance = abs(entry_price - stop_loss)
        tiers: list[TPTierState] = []
        for lv in tp_plan.levels:
            if state.direction == "LONG":
                price = entry_price + stop_distance * lv.ratio
            else:
                price = entry_price - stop_distance * lv.ratio
            tiers.append(TPTierState(
                price=round(price, 8),
                close_pct=lv.close_pct,
                move_sl_breakeven=lv.move_sl_breakeven,
                start_trail=lv.start_trail,
                trail_atr_mult=lv.trail_atr_mult,
                ratio=float(lv.ratio),
            ))

        state.entry_price = entry_price
        state.stop_loss = stop_loss
        state.original_stop_loss = stop_loss
        state.take_profit_1 = tiers[0].price if tiers else entry_price
        state.quantity_total = quantity_total
        state.quantity_remaining = quantity_total
        state.tp1_fraction = tiers[0].close_pct if tiers else 0.5
        state.trailing_stop = None
        state.tp_tiers = tiers
        state.current_tier_idx = 0
        return True

    # ---------------------------------------------------------------
    # 价格检查
    # ---------------------------------------------------------------

    def check(self, pk: str, current_price: float, atr_value: float) -> str | None:
        """
        检查价格是否触发止损/止盈。``pk`` 为 pos_key。

        Returns:
            ``"STOP_LOSS"`` / ``"TAKE_PROFIT_1"`` ... ``"TAKE_PROFIT_N"`` / ``"TRAILING_STOP"`` / None
        """
        state = self.stops.get(pk)
        if not state:
            return None

        if state.is_multi_tier:
            return self._check_multi(state, current_price, atr_value)

        if state.direction == "LONG":
            return self._check_long(state, current_price, atr_value)
        return self._check_short(state, current_price, atr_value)

    # --- 旧模式 ---

    def _check_long(self, state: StopState, price: float, atr_value: float) -> str | None:
        ep = float(state.entry_price)
        sl = float(state.stop_loss)
        eps_g = max(ep * 1e-8, 1e-12)
        if sl >= ep - eps_g:
            logger.error(
                "%s LONG 止损 %.8f 未低于入场 %.8f，跳过本次触发检查",
                state.symbol,
                sl,
                ep,
            )
            return None
        if price <= state.stop_loss:
            logger.warning("%s 触发止损 price=%.2f <= stop=%.2f", state.symbol, price, state.stop_loss)
            return "STOP_LOSS"

        if not state.tp1_hit and price >= state.take_profit_1:
            state.tp1_hit = True
            state.quantity_remaining = state.quantity_total * (1.0 - state.tp1_fraction)
            if state.tp1_fraction >= 1.0 - 1e-12:
                state.trailing_stop = None
                logger.info("%s TP1 触发，全额止盈平仓", state.symbol)
            else:
                state.trailing_stop = price - atr_value * self.trailing_atr_multiplier
                state.stop_loss = state.entry_price
                logger.info(
                    "%s TP1 触发，平仓%.0f%%，移动止损启动 trailing=%.2f, 止损移至保本=%.2f",
                    state.symbol, state.tp1_fraction * 100,
                    state.trailing_stop, state.stop_loss,
                )
            return "TAKE_PROFIT_1"

        if state.tp1_hit and state.trailing_stop is not None:
            new_trail = price - atr_value * self.trailing_atr_multiplier
            if new_trail > state.trailing_stop:
                state.trailing_stop = new_trail
                logger.debug("%s 更新移动止损: %.2f", state.symbol, new_trail)

            if price <= state.trailing_stop:
                logger.info(
                    "%s 移动止损触发 price=%.2f <= trail=%.2f",
                    state.symbol, price, state.trailing_stop,
                )
                return "TRAILING_STOP"

        return None

    def _check_short(self, state: StopState, price: float, atr_value: float) -> str | None:
        ep = float(state.entry_price)
        sl = float(state.stop_loss)
        eps_g = max(ep * 1e-8, 1e-12)
        if sl <= ep + eps_g:
            logger.error(
                "%s SHORT 止损 %.8f 未高于入场 %.8f，跳过本次触发检查",
                state.symbol,
                sl,
                ep,
            )
            return None
        if price >= state.stop_loss:
            logger.warning("%s 触发止损 price=%.2f >= stop=%.2f", state.symbol, price, state.stop_loss)
            return "STOP_LOSS"

        if not state.tp1_hit and price <= state.take_profit_1:
            state.tp1_hit = True
            state.quantity_remaining = state.quantity_total * (1.0 - state.tp1_fraction)
            if state.tp1_fraction >= 1.0 - 1e-12:
                state.trailing_stop = None
                logger.info("%s TP1 触发，全额止盈平仓", state.symbol)
            else:
                state.trailing_stop = price + atr_value * self.trailing_atr_multiplier
                state.stop_loss = state.entry_price
                logger.info(
                    "%s TP1 触发，平仓%.0f%%，移动止损启动 trailing=%.2f, 止损移至保本=%.2f",
                    state.symbol, state.tp1_fraction * 100,
                    state.trailing_stop, state.stop_loss,
                )
            return "TAKE_PROFIT_1"

        if state.tp1_hit and state.trailing_stop is not None:
            new_trail = price + atr_value * self.trailing_atr_multiplier
            if new_trail < state.trailing_stop:
                state.trailing_stop = new_trail

            if price >= state.trailing_stop:
                logger.info(
                    "%s 移动止损触发 price=%.2f >= trail=%.2f",
                    state.symbol, price, state.trailing_stop,
                )
                return "TRAILING_STOP"

        return None

    # --- 多档模式 ---

    def _check_multi(self, state: StopState, price: float, atr_value: float) -> str | None:
        is_long = state.direction == "LONG"
        ep = float(state.entry_price)
        sl = float(state.stop_loss)
        eps_g = max(ep * 1e-8, 1e-12)
        if is_long and sl >= ep - eps_g:
            logger.error(
                "%s LONG 止损 %.8f 未低于入场 %.8f，跳过本次触发检查",
                state.symbol,
                sl,
                ep,
            )
            return None
        if not is_long and sl <= ep + eps_g:
            logger.error(
                "%s SHORT 止损 %.8f 未高于入场 %.8f，跳过本次触发检查",
                state.symbol,
                sl,
                ep,
            )
            return None

        # 1. 止损
        if is_long and price <= state.stop_loss:
            logger.warning("%s 触发止损 price=%.2f <= stop=%.2f", state.symbol, price, state.stop_loss)
            return "STOP_LOSS"
        if not is_long and price >= state.stop_loss:
            logger.warning("%s 触发止损 price=%.2f >= stop=%.2f", state.symbol, price, state.stop_loss)
            return "STOP_LOSS"

        # 2. 当前档位检查
        tier = state.next_tier
        if tier and not tier.hit:
            triggered = (is_long and price >= tier.price) or (not is_long and price <= tier.price)
            if triggered:
                tier_idx = state.current_tier_idx
                tier.hit = True
                close_qty = state.quantity_total * tier.close_pct
                state.quantity_remaining = max(0.0, state.quantity_remaining - close_qty)

                if tier.move_sl_breakeven:
                    state.stop_loss = state.entry_price

                if tier.start_trail and tier.trail_atr_mult > 0:
                    if is_long:
                        state.trailing_stop = price - atr_value * tier.trail_atr_mult
                    else:
                        state.trailing_stop = price + atr_value * tier.trail_atr_mult
                    state.trailing_atr_mult = tier.trail_atr_mult

                state.current_tier_idx += 1
                n = tier_idx + 1

                next_t = state.next_tier
                next_info = f" 下一档TP{n+1}={next_t.price:.2f}" if next_t else " (最后一档)"
                trail_info = f" trail={state.trailing_stop:.2f}" if state.trailing_stop else ""
                logger.info(
                    "%s TP%d 触发 price=%.2f target=%.2f close=%.0f%% SL=%.2f%s%s",
                    state.symbol, n, price, tier.price,
                    tier.close_pct * 100, state.stop_loss,
                    trail_info, next_info,
                )
                return f"TAKE_PROFIT_{n}"

        # 3. 移动止损检查 + 更新
        if state.trailing_stop is not None:
            if is_long:
                new_trail = price - atr_value * state.trailing_atr_mult
                if new_trail > state.trailing_stop:
                    state.trailing_stop = new_trail
                if price <= state.trailing_stop:
                    logger.info(
                        "%s 移动止损触发 price=%.2f <= trail=%.2f",
                        state.symbol, price, state.trailing_stop,
                    )
                    return "TRAILING_STOP"
            else:
                new_trail = price + atr_value * state.trailing_atr_mult
                if new_trail < state.trailing_stop:
                    state.trailing_stop = new_trail
                if price >= state.trailing_stop:
                    logger.info(
                        "%s 移动止损触发 price=%.2f >= trail=%.2f",
                        state.symbol, price, state.trailing_stop,
                    )
                    return "TRAILING_STOP"

        return None

    # ---------------------------------------------------------------
    # 辅助
    # ---------------------------------------------------------------

    def remove(self, pk: str) -> None:
        """移除止损状态。``pk`` 为 pos_key（如 ``BTCUSDT:LONG``）。"""
        self.stops.pop(pk, None)

    def get_state(self, pk: str) -> StopState | None:
        """获取止损状态。``pk`` 为 pos_key。"""
        return self.stops.get(pk)
