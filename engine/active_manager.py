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

from utils.pos_key import sym_from_key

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
    last_averaging_fill_price: float | None
    # 首笔开仓数量（executor 内 base_qty），用于相对当前总手数判断补仓放大程度
    base_qty: float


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
        last_averaging_fill_price=info.get("last_averaging_fill_price"),
        base_qty=float(info.get("base_qty", qty)),
    )


def _fee_coverage_floor_pct(p: TradingProfile, ctx: PositionContext) -> float:
    """
    动态「费后安全」标价毛利下限：随假设往返手续费、ATR%、ADX 调整，无固定死参数。

    - 手续费占比越高 → 阈值按比例抬高；
    - ATR% 高（波动大）→ 略抬高，缓冲滑点与噪声；
    - ADX 低（偏震荡）→ 略抬高，减少假反转微利平仓。
    """
    fee = float(getattr(p, "fee_assume_round_trip_pct", 0.001) or 0.001)
    atrp = max(0.0, float(ctx.atr_pct or 0.0))
    adx = ctx.adx_value
    # 相对往返费的倍数：基础约 3.2×（相对此前 2.5× 微上调），再随行情微调
    mult = 3.2
    mult += min(1.15, atrp / 0.012 * 0.5)
    if adx is not None and adx < 24.0:
        mult += (24.0 - float(adx)) / 24.0 * 0.6
    mult = max(2.85, min(5.8, mult))
    raw = fee * mult
    floor_abs = max(0.00185, raw)
    return floor_abs


def _dynamic_reverse_signal_min_pct(p: TradingProfile, ctx: PositionContext) -> float:
    """信号反转全平：动态下限；仅当配置了 reverse_signal_min_profit_pct 时与其取较大值（不降低动态门槛）。"""
    dyn = _fee_coverage_floor_pct(p, ctx)
    if p.reverse_signal_min_profit_pct is not None:
        return max(dyn, float(p.reverse_signal_min_profit_pct))
    return dyn


def _dynamic_averaging_adverse_floor_bps(p: TradingProfile, ctx: PositionContext) -> float:
    """
    再补仓价位下限（bps）：在 profile 锚点 `averaging_min_adverse_floor_bps` 上，
    随波动率、趋势强度、已补层数、浮亏深度、相对首笔仓位放大倍数动态调整。
    """
    anchor = float(getattr(p, "averaging_min_adverse_floor_bps", 12.0))
    anchor = max(4.0, min(36.0, anchor))
    mult = 1.0

    atrp = max(0.0, float(ctx.atr_pct or 0.0))
    if atrp < 0.0045:
        mult += 0.45
    elif atrp < 0.007:
        mult += 0.24
    elif atrp > 0.028:
        mult -= 0.20

    adx = ctx.adx_value
    if adx is not None:
        if adx < 16.0:
            mult += 0.34
        elif adx < 22.0:
            mult += 0.16
        elif adx > 38.0:
            mult -= 0.10

    mult += min(0.58, 0.15 * max(0, ctx.averaging_count))

    ap = abs(float(ctx.pnl_pct or 0.0))
    if ap >= 0.04:
        mult += 0.38
    elif ap >= 0.025:
        mult += 0.24
    elif ap >= 0.012:
        mult += 0.11

    bq = max(1e-12, float(ctx.base_qty))
    scale = float(ctx.quantity) / bq
    if scale >= 2.2:
        mult += 0.20
    elif scale >= 1.55:
        mult += 0.09

    out = anchor * mult
    return max(5.0, min(50.0, out))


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

    # ---------- 1. 信号反转 + 标价毛利 ≥ 动态费后安全阈 → 全止盈 ----------
    min_rev = _dynamic_reverse_signal_min_pct(p, ctx)
    if (
        p.reverse_signal_close
        and ctx.signal_reversed
        and ctx.pnl_pct >= min_rev
        and ctx.signal_strength > p.entry_threshold * 0.8
    ):
        ap = ctx.atr_pct * 100
        ad = ctx.adx_value if ctx.adx_value is not None else -1.0
        return Decision(
            action=Action.FULL_TP,
            reason=(
                f"信号反转(str={ctx.signal_strength:.2f}) "
                f"标价{ctx.pnl_pct:.2%}≥动态阈{min_rev:.2%}(atr%={ap:.3f} adx={ad:.1f})→全止盈"
            ),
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

    # ---------- 3. 信号减弱 + 盈利 ≥ max(模板门槛, 动态费后安全阈×0.92) → 部分止盈 ----------
    fee_floor = _fee_coverage_floor_pct(p, ctx)
    smart_need = max(p.smart_tp_min_profit_pct, fee_floor * 0.92)
    if (
        ctx.pnl_pct >= smart_need
        and not ctx.signal_is_strong
        and (not ctx.signal_same_dir or ctx.signal_strength < p.entry_threshold)
    ):
        return Decision(
            action=Action.PARTIAL_TP,
            reason=(
                f"信号衰减(str={ctx.signal_strength:.2f}) 盈利{ctx.pnl_pct:.2%}"
                f"≥{smart_need:.2%} 部分止盈{p.smart_tp_close_fraction:.0%}"
            ),
            close_fraction=p.smart_tp_close_fraction,
        )

    # ---------- 4. 信号同向 + 亏损 → DCA 补仓 ----------
    if (
        p.use_position_averaging
        and ctx.signal_same_dir
        and ctx.pnl_pct < 0
        and ctx.averaging_count < p.averaging_max_adds
    ):
        # 动态最小补仓间隔：高噪音/低趋势时自动拉长，防止短时连续补仓
        adx = ctx.adx_value or 25.0
        interval_factor = 1.0
        if adx < 18:
            interval_factor += 0.35
        if ctx.atr_pct > 0.012:
            interval_factor += 0.25
        interval_factor += min(0.6, 0.12 * max(0, ctx.averaging_count))
        required_interval = max(
            20.0,
            float(p.averaging_min_interval_sec) * interval_factor,
        )
        if (now - ctx.last_averaging_ts) < required_interval:
            return Decision(
                action=Action.HOLD,
                reason=(
                    f"DCA间隔保护: 已过{now - ctx.last_averaging_ts:.0f}s"
                    f" < 需{required_interval:.0f}s"
                ),
            )

        # 须较锚定价（开仓均价 / 上次补仓成交价）再向亏损方向移动至少 k×ATR（避免同价位附近连补）
        if ctx.last_averaging_fill_price is not None:
            ma = float(p.averaging_min_adverse_since_last_atr)
            last_fp = float(ctx.last_averaging_fill_price)
            need_atr = float(ctx.atr_value) * max(0.08, ma)
            bps = _dynamic_averaging_adverse_floor_bps(p, ctx)
            need_floor = last_fp * max(0.0, bps) / 10000.0
            need = max(need_atr, need_floor)
            if ctx.direction == "LONG":
                adverse = last_fp - ctx.current_price
            else:
                adverse = ctx.current_price - last_fp
            if adverse < need:
                return Decision(
                    action=Action.HOLD,
                    reason=(
                        f"DCA价位保护: 较锚定价{last_fp:.4f}不利位移{adverse:.4f}"
                        f" < 需{need:.4f}(max k×ATR={need_atr:.4f}, 动态下限{bps:.1f}bps→{need_floor:.4f})"
                    ),
                )

        # 动态补仓间隔：噪音越大、补仓层数越深，下一档补仓触发越远
        if adx < 16:
            regime_factor = 1.35
        elif adx < 22:
            regime_factor = 1.20
        elif adx > 35:
            regime_factor = 0.92
        else:
            regime_factor = 1.0

        # ATR% 作为噪音近似：高波动时放大间隔，避免短时间打满补仓层
        if ctx.atr_pct > 0.018:
            noise_factor = 1.25
        elif ctx.atr_pct > 0.012:
            noise_factor = 1.12
        elif ctx.atr_pct < 0.007:
            noise_factor = 0.92
        else:
            noise_factor = 1.0

        ladder_factor = 1.0 + 0.28 * max(0, ctx.averaging_count)
        # 相对首笔仓位：总手数越大，下一档补仓要求的浮亏比例越高（避免越补越密）
        bq = max(1e-9, float(ctx.base_qty))
        size_ratio = max(1.0, float(ctx.quantity) / bq)
        size_factor = 1.0 + 0.14 * max(0.0, size_ratio - 1.0)
        size_factor = min(size_factor, 1.55)
        trigger_mult = (
            float(p.averaging_trigger_atr_mult)
            * regime_factor
            * noise_factor
            * ladder_factor
            * size_factor
        )
        trigger_mult = max(0.35, min(3.05, trigger_mult))
        dca_trigger_pct = ctx.atr_pct * trigger_mult
        if abs(ctx.pnl_pct) >= dca_trigger_pct:
            return Decision(
                action=Action.DCA,
                reason=(
                    f"同向信号(str={ctx.signal_strength:.2f}) 浮亏{ctx.pnl_pct:.2%}"
                    f" ≥ DCA触发{dca_trigger_pct:.2%}(k={trigger_mult:.2f})"
                    f" 第{ctx.averaging_count + 1}次补仓"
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
