"""补仓：须较上次补仓成交价再向不利方向移动至少 k×ATR。"""
from __future__ import annotations

import time

from engine.active_manager import Action, PositionContext, decide
from strategy.profile import TradingProfile
from strategy.signal import Signal, SignalType


def test_dca_blocked_when_no_additional_drop_since_last_fill() -> None:
    p = TradingProfile.turbo()
    sig = Signal(symbol="SOLUSDT", signal_type=SignalType.LONG, score=2.5)
    now = time.time()
    ctx = PositionContext(
        pk="SOLUSDT:LONG",
        symbol="SOLUSDT",
        direction="LONG",
        entry_price=84.5,
        current_price=84.48,
        quantity=3.0,
        pnl_pct=(84.48 - 84.5) / 84.5,
        atr_value=0.4,
        atr_pct=0.4 / 84.5,
        adx_value=20.0,
        signal=sig,
        signal_same_dir=True,
        signal_reversed=False,
        signal_strength=2.5,
        signal_is_strong=False,
        averaging_count=2,
        scale_in_count=0,
        hold_seconds=400.0,
        last_scale_in_ts=0.0,
        last_averaging_ts=now - 500.0,
        last_averaging_fill_price=84.48,
        base_qty=1.0,
    )
    d = decide(ctx, p)
    assert d.action == Action.HOLD
    assert "DCA价位保护" in d.reason


def test_dca_allowed_when_price_drops_further() -> None:
    p = TradingProfile.turbo()
    sig = Signal(symbol="SOLUSDT", signal_type=SignalType.LONG, score=2.5)
    now = time.time()
    ctx = PositionContext(
        pk="SOLUSDT:LONG",
        symbol="SOLUSDT",
        direction="LONG",
        entry_price=85.0,
        current_price=83.9,
        quantity=3.0,
        pnl_pct=(83.9 - 85.0) / 85.0,
        atr_value=0.4,
        atr_pct=0.4 / 85.0,
        adx_value=20.0,
        signal=sig,
        signal_same_dir=True,
        signal_reversed=False,
        signal_strength=2.5,
        signal_is_strong=False,
        averaging_count=2,
        scale_in_count=0,
        hold_seconds=400.0,
        last_scale_in_ts=0.0,
        last_averaging_ts=now - 500.0,
        last_averaging_fill_price=84.2,
        base_qty=1.0,
    )
    d = decide(ctx, p)
    assert d.action == Action.DCA


def test_dca_blocked_when_atr_tiny_but_bps_floor_requires_larger_move() -> None:
    """低波动 ATR 很小时，仅靠 k×ATR 会放行「几美分」连补；须用 bps 下限挡住。"""
    p = TradingProfile.turbo()
    sig = Signal(symbol="SOLUSDT", signal_type=SignalType.LONG, score=2.5)
    now = time.time()
    ctx = PositionContext(
        pk="SOLUSDT:LONG",
        symbol="SOLUSDT",
        direction="LONG",
        entry_price=84.5,
        current_price=84.40,
        quantity=3.0,
        pnl_pct=(84.40 - 84.5) / 84.5,
        atr_value=0.05,
        atr_pct=0.05 / 84.5,
        adx_value=20.0,
        signal=sig,
        signal_same_dir=True,
        signal_reversed=False,
        signal_strength=2.5,
        signal_is_strong=False,
        averaging_count=1,
        scale_in_count=0,
        hold_seconds=400.0,
        last_scale_in_ts=0.0,
        last_averaging_ts=now - 500.0,
        last_averaging_fill_price=84.48,
        base_qty=1.0,
    )
    d = decide(ctx, p)
    assert d.action == Action.HOLD
    assert "DCA价位保护" in d.reason
