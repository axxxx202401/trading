"""仪表盘 learning_hints 纯函数。"""
from __future__ import annotations

from web.services.dashboard_insight import _learning_hints


def test_learning_hints_mainnet_message() -> None:
    h = _learning_hints(
        False,
        {"strategies": [{"strategy": "A", "win_rate_pct": 30.0}]},
    )
    assert h["environment"] == "mainnet"
    assert h["mainnet_zh"]
    assert "A" in h["strategies_win_rate_below_40pct"]


def test_learning_hints_testnet() -> None:
    h = _learning_hints(True, {"strategies": []})
    assert h["environment"] == "testnet"
    assert h["testnet_zh"]
