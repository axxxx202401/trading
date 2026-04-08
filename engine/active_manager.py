"""
主动仓位管理引擎 (Active Position Manager)

替代被动的固定档位止盈止损——每个扫描周期重新评估行情，
动态决定: 加仓(scale-in) / 部分止盈 / 全止盈 / 补仓(DCA) / 收紧止损 / 继续持有。

交易所 SL/TP 挂单仅作安全网（防断网/宕机），真正的决策在此引擎。
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

from utils_pos_key import pos_key, sym_from_key

if TYPE_CHECKING:
    from engine.executor import OrderExecutor
    from risk.stop_loss import StopLossManager
    from strategy.profile import TradingProfile
    from strategy.signal import Signal

logger = logging.getLogger(__name__)


class Action(Enum):
    """决策引擎输出动作。"""
    HOLD = "hold"
    SCALE_IN = "scale_in"
    DCA = "dca"
    PARTIAL_TP = "partial_tp"
    FULL_TP = "full_tp"
    TIGHTEN_SL = "tighten_sl"
    STOP_LOSS = "stop_loss"


@dataclass
class PositionContext:
    """当前仓位上下文 — 供决策引擎使用。"""
    pk: str
    symbol: str
    direction: str
    entry_price: float
    current_price: float
    quantity: float
    pnl_pct: float
    atr_value: float
    atr_pct: float
    adx_value: float | None
    signal: Signal | None
    signal_same_dir: bool
    signal_reversed: bool
    signal_strength: float
    signal_is_strong: bool
    averaging_count: int
    scale_in_count: int
    hold_seconds: float
    last_scale_in_ts: float
    last_averaging_ts: float


@dataclass
class Decision:
    """决策引擎输出。"""
    action: Action
    reason: str
    close_fraction: float = 0.0
    add_qty_fraction: float = 0.0


def build_context(
    pk: str,
    executor: OrderExecutor,
    stop_manager: StopLossManager,
    signal: Signal | None,
    current_price: float,
    atr_value: float,
    adx_value: float | None,
    profile: TradingProfile,
) -> PositionContext | None:
    """从 executor/stop_manager 状态构建仓位上下文。"""
    info = executor._active_orders.get(pk)
    if not info or "plan" not in info:
        return None

    plan = info["plan"]
    entry = float(plan.entry_price)
    direction = plan.direction
    qty = float(plan.quantity)

    if direction == "LONG":
        pnl_pct = (current_price - entry) / entry if entry > 0 else 0.0
    else:
        pnl_pct = (entry - current_price) / entry if entry > 0 else 0.0

    ep = max(entry, 1e-6)
    atr_pct = atr_value / ep

    sig_dir = None
    if signal and not signal.is_wait:
        sig_dir = signal.direction
    elif signal:
        sig_dir = "SHORT" if signal.score < 0 else ("LONG" if signal.score > 0 else None)

    return PositionContext(
        pk=pk,
        symbol=sym_from_key(pk),
        direction=direction,
        entry_price=entry,
        current_price=current_price,
        quantity=qty,
        pnl_pct=pnl_pct,
        atr_value=atr_value,
        atr_pct=atr_pct,
        adx_value=adx_value,
        signal=signal,
        signal_same_dir=(sig_dir == direction),
        signal_reversed=(sig_dir is not None and sig_dir != direction),
        signal_strength=abs(signal.score) if signal else 0.0,
        signal_is_strong=signal.is_strong if signal else False,
        averaging_count=info.get("averaging_count", 0),
        scale_in_count=info.get("scale_in_count", 0),
        hold_seconds=time.time() - info.get("open_time", time.time()),
        last_scale_in_ts=info.get("last_scale_in_ts", 0.0),
        last_averaging_ts=info.get("last_averaging_ts", 0.0),
    )


def decide(ctx: PositionContext, profile: TradingProfile) -> Decision:
    """
    核心决策逻辑 — 根据仓位上下文和策略参数输出动作。

    优先级:
    1. 信号反转 + 盈利 → 全止盈
    2. 信号强同向 + 盈利 → 加仓
    3. 信号减弱 + 盈利充足 → 部分止盈
    4. 信号同向 + 亏损触发 DCA 条件 → 补仓
    5. 盈利中但信号中性 → 收紧止损到保本
    6. 其余 → 持有
    """
    now = time.time()
    p = profile

    # ---------- 1. 信号反转 + 盈利 → 全止盈 ----------
    if p.reverse_signal_close and ctx.signal_reversed and ctx.pnl_pct > 0:
        if ctx.signal_strength > p.entry_threshold * 0.8:
            return Decision(
                action=Action.FULL_TP,
                reason=f"信号反转(str={ctx.signal_strength:.2f}) 盈利{ctx.pnl_pct:.2%}→全止盈",
                close_fraction=1.0,
            )

    # ---------- 2. 信号强 + 同向 + 盈利 → 加仓 ----------
    if (
        p.scale_in_enabled
        and ctx.signal_same_dir
        and ctx.signal_is_strong
        and ctx.pnl_pct >= p.scale_in_min_profit_pct
        and ctx.scale_in_count < p.scale_in_max_adds
        and (now - ctx.last_scale_in_ts) >= p.scale_in_min_interval_sec
    ):
        return Decision(
            action=Action.SCALE_IN,
            reason=(
                f"强信号(str={ctx.signal_strength:.2f}) 盈利{ctx.pnl_pct:.2%}"
                f" 第{ctx.scale_in_count + 1}次加仓"
            ),
            add_qty_fraction=p.scale_in_qty_fraction,
        )

    # ---------- 3. 信号减弱 + 盈利充足 → 部分止盈 ----------
    if (
        ctx.pnl_pct >= p.smart_tp_min_profit_pct
        and not ctx.signal_is_strong
        and (not ctx.signal_same_dir or ctx.signal_strength < p.entry_threshold)
    ):
        return Decision(
            action=Action.PARTIAL_TP,
            reason=(
                f"信号衰减(str={ctx.signal_strength:.2f}) 盈利{ctx.pnl_pct:.2%}"
                f" 部分止盈{p.smart_tp_close_fraction:.0%}"
            ),
            close_fraction=p.smart_tp_close_fraction,
        )

    # ---------- 4. 信号同向 + 亏损 → DCA 补仓 ----------
    if (
        p.use_position_averaging
        and ctx.signal_same_dir
        and ctx.pnl_pct < 0
        and ctx.averaging_count < p.averaging_max_adds
        and (now - ctx.last_averaging_ts) >= p.averaging_min_interval_sec
    ):
        dca_trigger_pct = ctx.atr_pct * p.averaging_trigger_atr_mult
        if abs(ctx.pnl_pct) >= dca_trigger_pct:
            return Decision(
                action=Action.DCA,
                reason=(
                    f"同向信号(str={ctx.signal_strength:.2f}) 浮亏{ctx.pnl_pct:.2%}"
                    f" ≥ DCA触发{dca_trigger_pct:.2%} 第{ctx.averaging_count + 1}次补仓"
                ),
                add_qty_fraction=p.averaging_qty_fraction,
            )

    # ---------- 5. 信号反转 + 亏损但 DCA 未用完 → 继续持有等 DCA ----------
    if ctx.signal_reversed and ctx.pnl_pct < 0 and ctx.averaging_count < p.averaging_max_adds:
        return Decision(
            action=Action.HOLD,
            reason=(
                f"信号反转但 DCA 余{p.averaging_max_adds - ctx.averaging_count}次"
                f" 浮亏{ctx.pnl_pct:.2%}→持有等回血"
            ),
        )

    # ---------- 6. 盈利中 + 信号中性 → 收紧止损到保本 ----------
    if ctx.pnl_pct > ctx.atr_pct * 0.5 and not ctx.signal_is_strong:
        return Decision(
            action=Action.TIGHTEN_SL,
            reason=f"盈利{ctx.pnl_pct:.2%}→收紧SL至保本",
        )

    # ---------- 7. 默认 → 持有 ----------
    return Decision(
        action=Action.HOLD,
        reason=f"持有 pnl={ctx.pnl_pct:.2%} signal_str={ctx.signal_strength:.2f}",
    )
