"""动态止盈与动态止损倍数（ATR%、ADX）。"""
from __future__ import annotations

from strategy.dynamic_tp import (
    clamp_averaging_leg_vs_main_tp,
    compute_averaging_leg_take_profit,
    compute_dynamic_averaging_params,
    compute_dynamic_dca_qty_fraction_and_mark_factor,
    compute_stop_loss_atr_mult,
    compute_tp_from_signal,
)


def test_compute_stop_loss_atr_mult_quiet_market_widens() -> None:
    # 低 atr% → 倍数应高于锚
    m = compute_stop_loss_atr_mult(2.5, atr_value=500.0, entry_price=70000.0, adx_val=None)
    assert m > 2.5
    assert m <= 4.0


def test_compute_stop_loss_atr_mult_chop_adx_widens() -> None:
    m = compute_stop_loss_atr_mult(
        2.5, atr_value=1200.0, entry_price=70000.0, adx_val=12.0
    )
    assert m >= 2.5


def test_compute_tp_from_signal_capped() -> None:
    tp, _tp1 = compute_tp_from_signal(
        symbol="BTCUSDT",
        score=6.0,
        is_strong=True,
        entry_threshold=3.0,
        strong_threshold=5.0,
        base_tp_ratio=2.05,
        atr_value=800.0,
        entry_price=67000.0,
    )
    assert 1.08 <= tp <= 3.05


def test_compute_tp_low_vol_does_not_inflate() -> None:
    """低波动时止盈倍数不应被抬到过高（对比旧逻辑）。"""
    tp_hi, _ = compute_tp_from_signal(
        symbol="BTCUSDT",
        score=5.5,
        is_strong=False,
        entry_threshold=3.0,
        strong_threshold=5.0,
        base_tp_ratio=2.05,
        atr_value=400.0,
        entry_price=70000.0,
    )
    assert tp_hi <= 3.05


def test_dynamic_averaging_strong_trend_against_short_tightens() -> None:
    """空单亏损方向若多头显著占优，触发应更难、加仓应更小。"""
    t_lo, q_lo = compute_dynamic_averaging_params(
        "SHORT",
        0.75,
        0.35,
        atr_value=1200.0,
        entry_price=70000.0,
        adx_val=32.0,
        plus_di=38.0,
        minus_di=12.0,
    )
    t_neutral, q_neutral = compute_dynamic_averaging_params(
        "SHORT",
        0.75,
        0.35,
        atr_value=1200.0,
        entry_price=70000.0,
        adx_val=18.0,
        plus_di=22.0,
        minus_di=22.0,
    )
    assert t_lo >= t_neutral
    assert q_lo <= q_neutral


def test_dynamic_dca_qty_shrinks_with_deeper_loss_and_larger_position() -> None:
    """浮亏越深、相对首笔仓位越大 → 补仓比例应更小；标价因子略 >1（保守滑点）。"""
    base = dict(
        direction="LONG",
        base_trigger_atr_mult=0.75,
        base_qty_fraction=0.35,
        atr_value=1000.0,
        entry_price=70000.0,
        current_price=69500.0,
        adx_val=20.0,
        plus_di=22.0,
        minus_di=22.0,
        averaging_count=1,
        base_qty=1.0,
    )
    q_small_loss, m1 = compute_dynamic_dca_qty_fraction_and_mark_factor(
        **base,
        pnl_pct=-0.008,
        current_qty=1.5,
    )
    q_deep_loss, m2 = compute_dynamic_dca_qty_fraction_and_mark_factor(
        **base,
        pnl_pct=-0.055,
        current_qty=1.5,
    )
    assert q_deep_loss < q_small_loss
    assert 1.0 < m1 <= 1.004
    assert 1.0 < m2 <= 1.004


def test_dynamic_averaging_chop_easier_trigger() -> None:
    """低 ADX 震荡：相对中性 DI 时触发倍数略低于高 ADX。"""
    t_chop, _ = compute_dynamic_averaging_params(
        "LONG",
        0.75,
        0.35,
        atr_value=1000.0,
        entry_price=70000.0,
        adx_val=14.0,
        plus_di=20.0,
        minus_di=20.0,
    )
    t_trend, _ = compute_dynamic_averaging_params(
        "LONG",
        0.75,
        0.35,
        atr_value=1000.0,
        entry_price=70000.0,
        adx_val=28.0,
        plus_di=20.0,
        minus_di=20.0,
    )
    assert t_chop <= t_trend


def test_averaging_leg_tp_short_ordering() -> None:
    """空单：补仓止盈价应高于主止盈（行情先触及补仓止盈）。"""
    sd, tr, sc = 2000.0, 2.0, 0.72
    add = 67000.0
    leg = compute_averaging_leg_take_profit("SHORT", add, sd, tr, sc)
    main = 62500.0
    leg_c = clamp_averaging_leg_vs_main_tp("SHORT", leg, main, add)
    assert leg_c > main


def test_averaging_leg_tp_long_ordering() -> None:
    """多单：补仓止盈价应低于主止盈（反弹先触及补仓止盈）。"""
    sd, tr, sc = 2000.0, 2.0, 0.72
    add = 63000.0
    leg = compute_averaging_leg_take_profit("LONG", add, sd, tr, sc)
    main = 66000.0
    leg_c = clamp_averaging_leg_vs_main_tp("LONG", leg, main, add)
    assert leg_c < main
