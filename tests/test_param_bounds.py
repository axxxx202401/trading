"""strategy.param_bounds 夹紧逻辑。"""
from strategy.param_bounds import (
    apply_core_param_bounds,
    clamp_flat_params,
    resolve_strategy_kind,
)
from strategy.profile import TradingProfile


def test_resolve_prefers_strategy_style():
    assert resolve_strategy_kind("swing", {"strategy_style": "turbo"}) == "turbo"


def test_clamp_turbo_pulls_runaway_entry():
    d = {
        "entry_threshold": 2.35,
        "strong_threshold": 4.15,
        "stop_loss_atr_mult": 3.0,
        "tp_ratio": 1.0,
    }
    out, notes = clamp_flat_params(d, "turbo")
    assert out["entry_threshold"] <= 2.05
    assert out["strong_threshold"] <= 3.45
    assert notes


def test_apply_core_param_bounds_on_profile():
    p = TradingProfile.turbo()
    p.entry_threshold = 2.35
    p.strong_threshold = 4.0
    apply_core_param_bounds(p)
    assert p.entry_threshold <= 2.05
    assert p.strong_threshold >= p.entry_threshold + 0.18
