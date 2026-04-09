"""resolve_min_tp1_profit_fee_mult：锚点、上下限、品种偏移。"""
from strategy.dynamic_tp import resolve_min_tp1_profit_fee_mult


def test_disabled_returns_anchor():
    assert resolve_min_tp1_profit_fee_mult(
        2.9,
        strategy_style="turbo",
        symbol="SOLUSDT",
        atr_pct=0.02,
        adx_val=25.0,
        enabled=False,
    ) == 2.9


def test_clamped_to_turbo_bounds():
    out = resolve_min_tp1_profit_fee_mult(
        10.0,
        strategy_style="turbo",
        symbol="BTCUSDT",
        atr_pct=0.02,
        adx_val=25.0,
        enabled=True,
    )
    assert out <= 4.5
    assert out >= 2.85


def test_clamped_to_scalp_bounds():
    out = resolve_min_tp1_profit_fee_mult(
        10.0,
        strategy_style="scalp",
        symbol="BTCUSDT",
        atr_pct=0.02,
        adx_val=25.0,
    )
    assert out <= 5.5
    assert out >= 3.0


def test_clamped_to_swing_bounds():
    out = resolve_min_tp1_profit_fee_mult(
        10.0,
        strategy_style="swing",
        symbol="BTCUSDT",
        atr_pct=0.02,
        adx_val=25.0,
    )
    assert out <= 6.5
    assert out >= 3.5


def test_unknown_style_falls_back_to_swing_bounds():
    out = resolve_min_tp1_profit_fee_mult(
        10.0,
        strategy_style="unknown_kind",
        symbol="BTCUSDT",
        atr_pct=0.02,
        adx_val=25.0,
    )
    assert out <= 6.5
    assert out >= 3.5


def test_symbol_jitter_different_symbols():
    a = resolve_min_tp1_profit_fee_mult(
        3.0,
        strategy_style="turbo",
        symbol="SOLUSDT",
        atr_pct=0.014,
        adx_val=25.0,
    )
    b = resolve_min_tp1_profit_fee_mult(
        3.0,
        strategy_style="turbo",
        symbol="ETHUSDT",
        atr_pct=0.014,
        adx_val=25.0,
    )
    assert a != b
