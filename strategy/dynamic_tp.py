"""
智能动态多档止盈止损系统。

根据市场状态（MarketStateMachine）、ADX、ATR、信号强度自动生成 1~5 档 TP 梯度计划，
替代固定 tp_ratio。档位数量、间距、平仓比例、SL 宽度全部由行情实时决定。

向后兼容：保留 compute_tp_from_signal / compute_stop_loss_atr_mult 等旧接口。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

from strategy.market_state_machine import (
    MarketState,
    MarketStateMachineConfig,
    classify_market_state,
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------

@dataclass
class TPLevel:
    """单档止盈参数（比例式，实际价格由 StopLossManager 按 entry+SL 距离解析）。"""
    ratio: float            # TP 距离 = SL 距离 × ratio
    close_pct: float        # 平仓比例 (占总仓位 0~1)
    move_sl_breakeven: bool # 触发后 SL→保本
    start_trail: bool       # 触发后启动 / 更新移动止损
    trail_atr_mult: float   # 移动止损 ATR 倍数（start_trail=True 时有效）


@dataclass
class TPPlan:
    """动态多档止盈计划。"""
    levels: list[TPLevel] = field(default_factory=list)
    sl_atr_mult: float = 2.5
    market_state: str = "unknown"
    rationale: str = ""

    @property
    def effective_tp_ratio(self) -> float:
        """首档 TP 倍数 — PositionPlan / Sizer 向后兼容。"""
        return self.levels[0].ratio if self.levels else 1.5

    @property
    def effective_tp1_frac(self) -> float:
        """首档平仓比例。"""
        return self.levels[0].close_pct if self.levels else 0.5

    @property
    def total_close_pct(self) -> float:
        return sum(lv.close_pct for lv in self.levels)

    def summary(self) -> str:
        parts = [f"[{self.market_state}] {len(self.levels)}档 SL×{self.sl_atr_mult:.2f}"]
        for i, lv in enumerate(self.levels, 1):
            trail = f" trail={lv.trail_atr_mult:.1f}×ATR" if lv.start_trail else ""
            be = " →BE" if lv.move_sl_breakeven else ""
            parts.append(f"  TP{i}: {lv.ratio:.2f}× close={lv.close_pct:.0%}{be}{trail}")
        return "\n".join(parts)


# ---------------------------------------------------------------------------
# 每种市场状态的基准模板
# ---------------------------------------------------------------------------

def _strong_trend_tiers(adx: float) -> list[TPLevel]:
    """强趋势：4~5 档，让利润奔跑。"""
    tiers = [
        TPLevel(ratio=1.0,  close_pct=0.15, move_sl_breakeven=True,  start_trail=False, trail_atr_mult=0),
        TPLevel(ratio=2.0,  close_pct=0.20, move_sl_breakeven=False, start_trail=True,  trail_atr_mult=1.5),
        TPLevel(ratio=3.5,  close_pct=0.20, move_sl_breakeven=False, start_trail=True,  trail_atr_mult=1.0),
        TPLevel(ratio=5.0,  close_pct=0.20, move_sl_breakeven=False, start_trail=True,  trail_atr_mult=0.8),
    ]
    remaining = 1.0 - sum(t.close_pct for t in tiers)
    if adx is not None and adx > 45:
        tiers.append(
            TPLevel(ratio=7.0, close_pct=remaining, move_sl_breakeven=False, start_trail=True, trail_atr_mult=0.7),
        )
    else:
        tiers[-1] = TPLevel(
            ratio=tiers[-1].ratio, close_pct=tiers[-1].close_pct + remaining,
            move_sl_breakeven=False, start_trail=True, trail_atr_mult=0.8,
        )
    return tiers


def _weak_trend_tiers() -> list[TPLevel]:
    """弱趋势：3 档。"""
    return [
        TPLevel(ratio=1.2,  close_pct=0.30, move_sl_breakeven=True,  start_trail=False, trail_atr_mult=0),
        TPLevel(ratio=2.0,  close_pct=0.30, move_sl_breakeven=False, start_trail=True,  trail_atr_mult=1.2),
        TPLevel(ratio=3.0,  close_pct=0.40, move_sl_breakeven=False, start_trail=True,  trail_atr_mult=1.0),
    ]


def _range_tiers() -> list[TPLevel]:
    """震荡：1~2 档，快进快出。"""
    return [
        TPLevel(ratio=0.8, close_pct=0.60, move_sl_breakeven=True,  start_trail=False, trail_atr_mult=0),
        TPLevel(ratio=1.5, close_pct=0.40, move_sl_breakeven=False, start_trail=False, trail_atr_mult=0),
    ]


def _high_vol_tiers() -> list[TPLevel]:
    """高波动：2~3 档，提前锁利+宽移动止损。"""
    return [
        TPLevel(ratio=1.2,  close_pct=0.40, move_sl_breakeven=True,  start_trail=False, trail_atr_mult=0),
        TPLevel(ratio=2.0,  close_pct=0.30, move_sl_breakeven=False, start_trail=True,  trail_atr_mult=2.0),
        TPLevel(ratio=3.0,  close_pct=0.30, move_sl_breakeven=False, start_trail=True,  trail_atr_mult=1.8),
    ]


def _squeeze_tiers(adx: float) -> list[TPLevel]:
    """挤压蓄力：3~4 档，等待突破后多留仓位。"""
    tiers = [
        TPLevel(ratio=1.5,  close_pct=0.20, move_sl_breakeven=True,  start_trail=False, trail_atr_mult=0),
        TPLevel(ratio=3.0,  close_pct=0.25, move_sl_breakeven=False, start_trail=True,  trail_atr_mult=1.5),
        TPLevel(ratio=5.0,  close_pct=0.25, move_sl_breakeven=False, start_trail=True,  trail_atr_mult=1.0),
    ]
    remaining = 1.0 - sum(t.close_pct for t in tiers)
    if adx is not None and adx > 25:
        tiers.append(
            TPLevel(ratio=7.0, close_pct=remaining, move_sl_breakeven=False, start_trail=True, trail_atr_mult=0.8),
        )
    else:
        tiers[-1] = TPLevel(
            ratio=tiers[-1].ratio, close_pct=tiers[-1].close_pct + remaining,
            move_sl_breakeven=False, start_trail=True, trail_atr_mult=1.0,
        )
    return tiers


_STATE_TIER_FACTORY: dict[MarketState, object] = {
    MarketState.STRONG_TREND: _strong_trend_tiers,
    MarketState.WEAK_TREND: _weak_trend_tiers,
    MarketState.RANGE: _range_tiers,
    MarketState.HIGH_VOL: _high_vol_tiers,
    MarketState.SQUEEZE: _squeeze_tiers,
}

_SL_ADJ: dict[MarketState, float] = {
    MarketState.STRONG_TREND: 0.3,
    MarketState.WEAK_TREND: 0.0,
    MarketState.RANGE: -0.3,
    MarketState.HIGH_VOL: 0.5,
    MarketState.SQUEEZE: 0.0,
}


# ---------------------------------------------------------------------------
# Scalp 专属 TP 模板：1~2 档，快进快出
# ---------------------------------------------------------------------------

def _scalp_strong_trend_tiers() -> list[TPLevel]:
    return [
        TPLevel(ratio=1.0,  close_pct=0.50, move_sl_breakeven=True,  start_trail=False, trail_atr_mult=0),
        TPLevel(ratio=1.5,  close_pct=0.50, move_sl_breakeven=False, start_trail=True,  trail_atr_mult=1.0),
    ]


def _scalp_weak_trend_tiers() -> list[TPLevel]:
    return [
        TPLevel(ratio=1.0, close_pct=1.0, move_sl_breakeven=False, start_trail=False, trail_atr_mult=0),
    ]


def _scalp_range_tiers() -> list[TPLevel]:
    return [
        TPLevel(ratio=0.8, close_pct=1.0, move_sl_breakeven=False, start_trail=False, trail_atr_mult=0),
    ]


def _scalp_high_vol_tiers() -> list[TPLevel]:
    return [
        TPLevel(ratio=0.8, close_pct=0.60, move_sl_breakeven=True,  start_trail=False, trail_atr_mult=0),
        TPLevel(ratio=1.2, close_pct=0.40, move_sl_breakeven=False, start_trail=False, trail_atr_mult=0),
    ]


def _scalp_squeeze_tiers() -> list[TPLevel]:
    return [
        TPLevel(ratio=1.2, close_pct=0.40, move_sl_breakeven=True,  start_trail=False, trail_atr_mult=0),
        TPLevel(ratio=2.0, close_pct=0.60, move_sl_breakeven=False, start_trail=True,  trail_atr_mult=1.2),
    ]


_SCALP_STATE_TIER_FACTORY: dict[MarketState, object] = {
    MarketState.STRONG_TREND: _scalp_strong_trend_tiers,
    MarketState.WEAK_TREND: _scalp_weak_trend_tiers,
    MarketState.RANGE: _scalp_range_tiers,
    MarketState.HIGH_VOL: _scalp_high_vol_tiers,
    MarketState.SQUEEZE: _scalp_squeeze_tiers,
}

_SCALP_SL_ADJ: dict[MarketState, float] = {
    MarketState.STRONG_TREND: 0.1,
    MarketState.WEAK_TREND: 0.0,
    MarketState.RANGE: -0.2,
    MarketState.HIGH_VOL: 0.2,
    MarketState.SQUEEZE: 0.0,
}


# ---------------------------------------------------------------------------
# Turbo 极速 DCA 均值回归 — 单档全出，极小止盈目标
# ---------------------------------------------------------------------------

def _turbo_single_tier() -> list[TPLevel]:
    """turbo 默认：1 档全出，极小 ratio 快速锁利。"""
    return [TPLevel(ratio=0.8, close_pct=1.0, move_sl_breakeven=False, start_trail=False, trail_atr_mult=0)]


def _turbo_high_vol_tier() -> list[TPLevel]:
    """高波动时稍放宽 ratio，利用波动获取更多利润。"""
    return [TPLevel(ratio=1.0, close_pct=1.0, move_sl_breakeven=False, start_trail=False, trail_atr_mult=0)]


def _turbo_range_tier() -> list[TPLevel]:
    """震荡行情最适合 turbo：均值回归概率高，ratio 可稍大。"""
    return [TPLevel(ratio=1.1, close_pct=1.0, move_sl_breakeven=False, start_trail=False, trail_atr_mult=0)]


def _turbo_strong_trend_tier() -> list[TPLevel]:
    """强趋势不利于 turbo 逆势回归，ratio 收紧、快速脱身。"""
    return [TPLevel(ratio=0.6, close_pct=1.0, move_sl_breakeven=False, start_trail=False, trail_atr_mult=0)]


_TURBO_STATE_TIER_FACTORY: dict[MarketState, object] = {
    MarketState.STRONG_TREND: _turbo_strong_trend_tier,
    MarketState.WEAK_TREND: _turbo_single_tier,
    MarketState.RANGE: _turbo_range_tier,
    MarketState.HIGH_VOL: _turbo_high_vol_tier,
    MarketState.SQUEEZE: _turbo_single_tier,
}

_TURBO_SL_ADJ: dict[MarketState, float] = {
    MarketState.STRONG_TREND: 0.15,
    MarketState.WEAK_TREND: 0.0,
    MarketState.RANGE: -0.15,
    MarketState.HIGH_VOL: 0.2,
    MarketState.SQUEEZE: 0.05,
}


# ---------------------------------------------------------------------------
# 修正因子
# ---------------------------------------------------------------------------

def _adx_modifier(adx_val: float | None) -> float:
    """ADX 修正 — 趋势越强目标越远。"""
    if adx_val is None:
        return 1.0
    if adx_val > 40:
        return 1.15
    if adx_val < 20:
        return 0.85
    return 1.0


def _atr_pct_modifier(atr_pct: float) -> tuple[float, float]:
    """ATR% 修正 → (ratio_mult, sl_adj)。"""
    if atr_pct > 0.030:
        return 1.10, 0.2
    if atr_pct > 0.020:
        return 1.0, 0.1
    if atr_pct < 0.008:
        return 0.90, -0.15
    return 1.0, 0.0


def _signal_modifier(score: float, is_strong: bool, entry_threshold: float, strong_threshold: float) -> float:
    """信号强度修正。"""
    if is_strong:
        return 1.10
    denom = max(strong_threshold - entry_threshold, 1e-6)
    strength = min(1.0, max(0.0, (abs(score) - entry_threshold) / denom))
    return 1.0 + 0.05 * strength


# ---------------------------------------------------------------------------
# 核心：生成 TPPlan
# ---------------------------------------------------------------------------

def generate_tp_plan(
    *,
    adx_val: float | None = None,
    atr_pctile: float | None = None,
    bb_squeeze: bool | None = None,
    signal_score: float = 0.0,
    signal_is_strong: bool = False,
    entry_threshold: float = 3.5,
    strong_threshold: float = 5.0,
    base_sl_atr_mult: float = 2.5,
    base_tp_ratio: float = 5.0,
    atr_value: float = 0.0,
    entry_price: float = 0.0,
    symbol: str = "",
    msm_cfg: MarketStateMachineConfig | None = None,
    strategy_style: str = "swing",
    fee_round_trip_pct: float = 0.001,
    min_tp1_profit_fee_mult: float = 2.5,
    dca_max_adds: int = 0,
    dca_trigger_atr_mult: float = 0.0,
) -> TPPlan:
    """
    根据市场状态和行情指标生成自适应多档止盈计划。

    strategy_style:
        "swing" — 3~5 档梯度，让利润奔跑（趋势跟踪）
        "scalp" — 1~2 档快速锁利（动量捕捉）

    Returns:
        TPPlan，内含 1~5 档 TPLevel + 自适应 SL 倍数。
    """
    cfg = msm_cfg or MarketStateMachineConfig()
    state = classify_market_state(adx_val, atr_pctile, bb_squeeze, cfg)

    is_scalp = strategy_style == "scalp"
    is_turbo = strategy_style == "turbo"

    # --- 1. 获取基础档位模板 ---
    if is_turbo:
        factory = _TURBO_STATE_TIER_FACTORY.get(state, _turbo_single_tier)
        tiers = factory()
    elif is_scalp:
        factory = _SCALP_STATE_TIER_FACTORY.get(state, _scalp_weak_trend_tiers)
        tiers = factory()
    else:
        factory = _STATE_TIER_FACTORY.get(state, _weak_trend_tiers)
        if state in (MarketState.STRONG_TREND, MarketState.SQUEEZE):
            tiers = factory(adx_val)
        else:
            tiers = factory()

    # --- 2. 计算修正因子 ---
    adx_mod = _adx_modifier(adx_val)
    ep = max(entry_price, 1e-6)
    atr_pct = atr_value / ep if atr_value > 0 else 0.015
    ratio_mod, sl_adj_atr = _atr_pct_modifier(atr_pct)
    sig_mod = _signal_modifier(signal_score, signal_is_strong, entry_threshold, strong_threshold)

    combined_ratio_mod = adx_mod * ratio_mod * sig_mod

    # --- 3. 应用修正到每一档 ---
    max_ratio = 1.5 if is_turbo else (3.0 if is_scalp else 8.0)
    min_ratio = 1.0
    adjusted: list[TPLevel] = []
    for lv in tiers:
        new_ratio = round(max(min_ratio, min(max_ratio, lv.ratio * combined_ratio_mod)), 3)
        new_trail = round(lv.trail_atr_mult * (1.0 + (ratio_mod - 1.0) * 0.5), 2) if lv.start_trail else 0
        adjusted.append(TPLevel(
            ratio=new_ratio,
            close_pct=lv.close_pct,
            move_sl_breakeven=lv.move_sl_breakeven,
            start_trail=lv.start_trail,
            trail_atr_mult=max(0.4, min(3.0, new_trail)),
        ))

    # swing 模式：ADX < 18 且非震荡时减少一档（如 4→3），合并最后两档
    if not is_scalp and adx_val is not None and adx_val < 18 and state not in (MarketState.RANGE,) and len(adjusted) > 2:
        last = adjusted.pop()
        adjusted[-1] = TPLevel(
            ratio=adjusted[-1].ratio,
            close_pct=adjusted[-1].close_pct + last.close_pct,
            move_sl_breakeven=adjusted[-1].move_sl_breakeven,
            start_trail=last.start_trail or adjusted[-1].start_trail,
            trail_atr_mult=max(adjusted[-1].trail_atr_mult, last.trail_atr_mult),
        )

    # --- 4. 计算自适应 SL 倍数 ---
    sl_base = max(0.8 if is_turbo else 1.2, min(3.8, float(base_sl_atr_mult)))
    sl_adj_map = _TURBO_SL_ADJ if is_turbo else (_SCALP_SL_ADJ if is_scalp else _SL_ADJ)
    sl_state_adj = sl_adj_map.get(state, 0.0)
    sl_lo = 1.0 if is_turbo else 1.55
    sl_mult = round(max(sl_lo, min(4.0, sl_base + sl_state_adj + sl_adj_atr)), 4)

    # --- 4a. DCA 补仓感知：SL 必须在所有 DCA 触发点之外 ---
    if dca_max_adds > 0 and dca_trigger_atr_mult > 0:
        # 高噪音/低趋势环境扩大 DCA 地板，避免应当容错时被提前扫损
        noise_factor = 1.2 if atr_pct > 0.012 else 1.0
        trend_factor = 1.15 if (adx_val is not None and adx_val < 18) else 1.0
        dca_depth_atr = (dca_max_adds + 1) * dca_trigger_atr_mult * noise_factor * trend_factor + 0.5
        if sl_mult < dca_depth_atr:
            logger.info(
                "[DynamicTP] %s SL×%.3f 低于 DCA 地板 %.3f (DCA %d次 trigger×%.2f)，已抬升",
                symbol, sl_mult, dca_depth_atr, dca_max_adds, dca_trigger_atr_mult,
            )
            sl_mult = round(min(8.0, dca_depth_atr), 4)

    # --- 4b. 最低绝对 SL 距离：低波动时防止 SL 过近 ---
    min_sl_pct = 0.005 if is_turbo else (0.008 if is_scalp else 0.012)
    if atr_pct > 0:
        needed_mult = min_sl_pct / atr_pct
        if sl_mult < needed_mult:
            logger.info(
                "[DynamicTP] %s SL×%.3f (%.3f%%) 低于最低距离 %.2f%%，SL 倍数提升至 %.3f",
                symbol, sl_mult, sl_mult * atr_pct * 100, min_sl_pct * 100, needed_mult,
            )
            sl_mult = round(min(8.0, needed_mult), 4)

    # --- 5. 手续费感知：确保每档 TP 距离能覆盖 fee × mult ---
    #
    # TP 价格距离 = ATR × sl_mult × ratio，即 TP% = atr_pct × sl_mult × ratio
    # 盈利条件：atr_pct × sl_mult × ratio >= fee_pct × mult
    # → ratio >= fee_pct × mult / (atr_pct × sl_mult)
    #
    # 加 5% 安全余量避免卡在边界被 PositionSizer 拒绝
    if atr_pct > 0 and sl_mult > 0 and fee_round_trip_pct > 0 and min_tp1_profit_fee_mult > 0:
        fee_floor_ratio = (fee_round_trip_pct * min_tp1_profit_fee_mult * 1.05) / (atr_pct * sl_mult)
        fee_floor_ratio = round(fee_floor_ratio, 3)
        floored = False
        for i, lv in enumerate(adjusted):
            if lv.ratio < fee_floor_ratio:
                adjusted[i] = TPLevel(
                    ratio=min(max_ratio, fee_floor_ratio),
                    close_pct=lv.close_pct,
                    move_sl_breakeven=lv.move_sl_breakeven,
                    start_trail=lv.start_trail,
                    trail_atr_mult=lv.trail_atr_mult,
                )
                floored = True
        if floored:
            logger.info(
                "[DynamicTP] %s 手续费地板生效: fee=%.4f%% mult=%.1f ATR%%=%.4f SL×%.3f → 最小ratio=%.3f",
                symbol, fee_round_trip_pct * 100, min_tp1_profit_fee_mult,
                atr_pct, sl_mult, fee_floor_ratio,
            )

    # --- 6. 归一化 close_pct 确保总和 = 1.0 ---
    total = sum(lv.close_pct for lv in adjusted)
    if abs(total - 1.0) > 0.01:
        for lv in adjusted:
            lv.close_pct = round(lv.close_pct / total, 4)

    style_tag = "turbo" if is_turbo else ("scalp" if is_scalp else "swing")
    rationale = (
        f"[{style_tag}] state={state.value} ADX={adx_val or 0:.1f} ATR%={atr_pct:.4f} "
        f"mods=adx×{adx_mod:.2f}·atr×{ratio_mod:.2f}·sig×{sig_mod:.2f} "
        f"tiers={len(adjusted)} SL×{sl_mult:.3f}"
    )

    plan = TPPlan(
        levels=adjusted,
        sl_atr_mult=sl_mult,
        market_state=state.value,
        rationale=rationale,
    )

    logger.info("[DynamicTP] %s %s", symbol, rationale)
    return plan


# ---------------------------------------------------------------------------
# 向后兼容：原有函数保持不变
# ---------------------------------------------------------------------------

def compute_stop_loss_atr_mult(
    base_mult: float,
    atr_value: float,
    entry_price: float,
    adx_val: float | None,
) -> float:
    """在 profile 的 ``stop_loss_atr_mult`` 锚点上调出实盘倍数，夹在 [1.55, 4.0]。"""
    try:
        b = float(base_mult)
    except (TypeError, ValueError):
        b = 2.2
    b = max(1.2, min(3.8, b))

    ep = float(entry_price) if entry_price and entry_price > 0 else 1.0
    av = float(atr_value) if atr_value and atr_value > 0 else 0.0
    atr_pct = av / ep if ep > 0 else 0.015

    m = b
    if atr_pct < 0.0075:
        m *= 1.14
    elif atr_pct < 0.011:
        m *= 1.08
    elif atr_pct > 0.040:
        m *= 1.10
    elif atr_pct > 0.030:
        m *= 1.05

    if adx_val is not None:
        try:
            ax = float(adx_val)
        except (TypeError, ValueError):
            ax = None
        if ax is not None:
            if ax < 15.5:
                m *= 1.06
            elif ax > 34.0:
                m *= 0.97

    return round(max(1.55, min(4.0, m)), 4)


def compute_tp_from_signal(
    symbol: str,
    score: float,
    is_strong: bool,
    entry_threshold: float,
    strong_threshold: float,
    base_tp_ratio: float,
    atr_value: float,
    entry_price: float,
) -> tuple[float, float]:
    """
    旧版单档动态 TP（保留向后兼容）。

    Returns:
        (tp_ratio, tp1_close_fraction)
    """
    abs_s = abs(score)
    entry_eff = entry_threshold
    strong_eff = strong_threshold
    denom = max(strong_eff - entry_eff, 1e-6)
    strength = min(1.0, max(0.0, (abs_s - entry_eff) / denom))

    lo = max(1.12, base_tp_ratio * 0.80)
    hi = min(3.15, base_tp_ratio * 1.22)
    tp_ratio = lo + (hi - lo) * strength
    if is_strong:
        tp_ratio = min(hi, tp_ratio * 1.04)

    ep = entry_price if entry_price > 0 else 1.0
    atr_pct = atr_value / ep if atr_value > 0 else 0.015
    if atr_pct > 0.028:
        tp_ratio *= 0.88
    elif atr_pct < 0.009:
        tp_ratio *= 0.90
    elif atr_pct < 0.014:
        tp_ratio *= 0.95

    tp_ratio = max(1.08, min(3.05, tp_ratio))

    frac_lo, frac_hi = 0.38, 1.0
    tp1 = frac_lo + (frac_hi - frac_lo) * strength
    if is_strong:
        tp1 = max(tp1, 0.88)
    tp1 = min(1.0, max(0.12, tp1))

    return round(tp_ratio, 4), round(tp1, 4)


def compute_dynamic_averaging_params(
    direction: str,
    base_trigger_atr_mult: float,
    base_qty_fraction: float,
    atr_value: float,
    entry_price: float,
    adx_val: float | None,
    plus_di: float | None,
    minus_di: float | None,
) -> tuple[float, float]:
    """补仓触发距离与单笔加仓比例随行情调节。"""
    try:
        b_t = float(base_trigger_atr_mult)
    except (TypeError, ValueError):
        b_t = 0.75
    try:
        b_q = float(base_qty_fraction)
    except (TypeError, ValueError):
        b_q = 0.35
    b_t = max(0.35, min(1.45, b_t))
    b_q = max(0.12, min(0.72, b_q))

    ep = float(entry_price) if entry_price and entry_price > 0 else 1.0
    av = float(atr_value) if atr_value and atr_value > 0 else ep * 0.02
    atr_pct = av / ep if ep > 0 else 0.015

    try:
        adx_f = float(adx_val) if adx_val is not None else 20.0
    except (TypeError, ValueError):
        adx_f = 20.0
    adx_f = max(0.0, min(60.0, adx_f))

    trend_against = 0.0
    if plus_di is not None and minus_di is not None:
        try:
            pdi = float(plus_di)
            mdi = float(minus_di)
        except (TypeError, ValueError):
            pdi, mdi = 25.0, 25.0
        if direction.upper() == "SHORT":
            trend_against = max(0.0, min(1.0, (pdi - mdi) / 45.0)) * min(1.0, adx_f / 30.0)
        else:
            trend_against = max(0.0, min(1.0, (mdi - pdi) / 45.0)) * min(1.0, adx_f / 30.0)
    else:
        trend_against = 0.1 * min(1.0, adx_f / 35.0)

    tr_scale = 1.0 + 0.48 * trend_against
    if adx_f < 16.5:
        tr_scale *= 0.90
    if atr_pct > 0.032:
        tr_scale *= 1.08
    elif atr_pct < 0.008:
        tr_scale *= 0.96

    qty_scale = 1.0 - 0.48 * trend_against
    if atr_pct > 0.032:
        qty_scale *= 0.84
    elif atr_pct < 0.008:
        qty_scale *= 0.90

    trigger = b_t * tr_scale
    qty_f = b_q * qty_scale

    trigger = max(0.42, min(1.38, trigger))
    qty_f = max(0.14, min(0.58, qty_f))

    return round(trigger, 4), round(qty_f, 4)


def compute_averaging_leg_take_profit(
    direction: str,
    add_fill_price: float,
    stop_distance: float,
    tp_ratio: float,
    leg_tp_scale: float,
) -> float:
    """以补仓成交价为基准的第一段止盈价。"""
    try:
        scale = float(leg_tp_scale)
    except (TypeError, ValueError):
        scale = 0.72
    scale = max(0.22, min(1.15, scale))
    sd = float(stop_distance) if stop_distance > 0 else 0.0
    tr = float(tp_ratio) if tp_ratio > 0 else 1.5
    dist = sd * tr * scale
    af = float(add_fill_price)
    if direction.upper() == "LONG":
        return af + dist
    return af - dist


def clamp_averaging_leg_vs_main_tp(
    direction: str,
    tp_leg: float,
    tp_main: float,
    add_fill_price: float,
) -> float:
    """保证行情路径上「补仓止盈」先于「主止盈」触发。"""
    leg = float(tp_leg)
    main = float(tp_main)
    af = float(add_fill_price)
    if direction.upper() == "SHORT":
        if leg > main:
            return leg
        gap = max(abs(af - main) * 0.07, af * 1e-5)
        return min(af - 1e-6, main + gap)
    else:
        if leg < main:
            return leg
        gap = max(abs(af - main) * 0.07, af * 1e-5)
        return max(af + 1e-6, main - gap)
