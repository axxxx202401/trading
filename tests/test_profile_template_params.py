"""strategy_templates.params 与 TradingProfile 序列化一致。"""
from __future__ import annotations

from strategy.profile import (
    STRATEGY_CONFIG_KEYS,
    TradingProfile,
    trading_profile_to_template_params,
)


def test_trading_profile_to_template_params_roundtrip_keys() -> None:
    p = TradingProfile.swing(capital=4000.0)
    d = trading_profile_to_template_params(p)
    assert d.get("enabled") is True
    assert "entry_threshold" in d
    for k in d:
        if k == "enabled":
            continue
        assert k in STRATEGY_CONFIG_KEYS, k
