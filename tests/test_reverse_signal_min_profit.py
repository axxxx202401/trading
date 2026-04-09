"""信号反转全平 / 智能减仓：标价毛利动态门槛须覆盖手续费。"""
from __future__ import annotations

from engine.active_manager import (
    PositionContext,
    _dynamic_reverse_signal_min_pct,
    _fee_coverage_floor_pct,
    decide,
)
from strategy.profile import TradingProfile
from strategy.signal import Signal, SignalType


def _ctx(
    *,
    pnl_pct: float,
    atr_pct: float = 0.008,
    adx: float | None = 22.0,
    reversed_sig: bool = True,
) -> PositionContext:
    sig = Signal(symbol="BTCUSDT", signal_type=SignalType.STRONG_LONG, score=2.5)
    return PositionContext(
        pk="BTCUSDT:SHORT",
        symbol="BTCUSDT",
        direction="SHORT",
        entry_price=100.0,
        current_price=100.0 * (1.0 - pnl_pct),
        quantity=1.0,
        pnl_pct=pnl_pct,
        atr_value=100.0 * atr_pct,
        atr_pct=atr_pct,
        adx_value=adx,
        signal=sig,
        signal_same_dir=False,
        signal_reversed=reversed_sig,
        signal_strength=2.5,
        signal_is_strong=True,
        averaging_count=0,
        scale_in_count=0,
        hold_seconds=60.0,
        last_scale_in_ts=0.0,
        last_averaging_ts=0.0,
        last_averaging_fill_price=None,
        base_qty=1.0,
    )


def test_fee_floor_rises_with_high_atr() -> None:
    p = TradingProfile.turbo()
    low = _fee_coverage_floor_pct(p, _ctx(pnl_pct=0.01, atr_pct=0.006))
    high = _fee_coverage_floor_pct(p, _ctx(pnl_pct=0.01, atr_pct=0.022))
    assert high >= low


def test_fee_floor_rises_in_low_adx_chop() -> None:
    p = TradingProfile.turbo()
    trend = _fee_coverage_floor_pct(p, _ctx(pnl_pct=0.01, adx=28.0))
    chop = _fee_coverage_floor_pct(p, _ctx(pnl_pct=0.01, adx=12.0))
    assert chop >= trend


def test_reverse_close_skipped_when_gross_below_dynamic_threshold() -> None:
    """微利（如 0.04%）低于动态阈 → 不因反转全平。"""
    p = TradingProfile.turbo()
    ctx = _ctx(pnl_pct=0.0004, atr_pct=0.01, adx=20.0)
    min_rev = _dynamic_reverse_signal_min_pct(p, ctx)
    assert ctx.pnl_pct < min_rev
    d = decide(ctx, p)
    assert d.action.value != "full_tp"


def test_reverse_close_when_above_dynamic_threshold() -> None:
    p = TradingProfile.turbo()
    ctx = _ctx(pnl_pct=0.012, atr_pct=0.01, adx=22.0)
    min_rev = _dynamic_reverse_signal_min_pct(p, ctx)
    assert ctx.pnl_pct >= min_rev
    d = decide(ctx, p)
    assert d.action.value == "full_tp"
