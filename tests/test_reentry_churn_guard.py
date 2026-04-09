"""平仓后短时同向近价再开拦截（防无效换手手续费）。"""
from __future__ import annotations

import time
from unittest.mock import MagicMock

from engine.strategy_instance import StrategyInstance
from strategy.profile import TradingProfile


def _stub_profile(**kwargs: object) -> TradingProfile:
    p = TradingProfile.turbo()
    for k, v in kwargs.items():
        setattr(p, k, v)
    return p


def test_reentry_churn_blocks_when_near_price_and_recent() -> None:
    p = _stub_profile(reentry_churn_cooldown_sec=180, reentry_churn_min_bps=12.0)

    class Stub:
        profile = p
        data_feed = MagicMock()
        _reentry_last_flat = {"SOLUSDT": (time.time(), 84.55, "LONG")}

    stub = Stub()
    block, msg = StrategyInstance._check_reentry_churn_guard(
        stub, "SOLUSDT", "LONG", 84.56
    )
    assert block is True
    assert "bps" in msg


def test_reentry_churn_allows_when_price_moved_enough() -> None:
    p = _stub_profile(reentry_churn_cooldown_sec=180, reentry_churn_min_bps=12.0)

    class Stub:
        profile = p
        data_feed = MagicMock()
        _reentry_last_flat = {"SOLUSDT": (time.time(), 84.55, "LONG")}

    stub = Stub()
    block, _ = StrategyInstance._check_reentry_churn_guard(
        stub, "SOLUSDT", "LONG", 86.0
    )
    assert block is False


def test_reentry_churn_allows_after_cooldown_elapsed() -> None:
    p = _stub_profile(reentry_churn_cooldown_sec=60, reentry_churn_min_bps=12.0)

    class Stub:
        profile = p
        data_feed = MagicMock()
        _reentry_last_flat = {"SOLUSDT": (time.time() - 120.0, 84.55, "LONG")}

    stub = Stub()
    block, _ = StrategyInstance._check_reentry_churn_guard(
        stub, "SOLUSDT", "LONG", 84.56
    )
    assert block is False


def test_reentry_churn_disabled_when_cooldown_zero() -> None:
    p = _stub_profile(reentry_churn_cooldown_sec=0, reentry_churn_min_bps=12.0)

    class Stub:
        profile = p
        data_feed = MagicMock()
        _reentry_last_flat = {"SOLUSDT": (time.time(), 84.55, "LONG")}

    stub = Stub()
    block, _ = StrategyInstance._check_reentry_churn_guard(
        stub, "SOLUSDT", "LONG", 84.56
    )
    assert block is False


def test_reentry_churn_ignores_opposite_direction() -> None:
    p = _stub_profile(reentry_churn_cooldown_sec=180, reentry_churn_min_bps=12.0)

    class Stub:
        profile = p
        data_feed = MagicMock()
        _reentry_last_flat = {"SOLUSDT": (time.time(), 84.55, "LONG")}

    stub = Stub()
    block, _ = StrategyInstance._check_reentry_churn_guard(
        stub, "SOLUSDT", "SHORT", 84.56
    )
    assert block is False
