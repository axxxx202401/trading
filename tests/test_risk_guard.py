"""风控守卫：日亏上限、连续亏损冷静期。"""
from __future__ import annotations

from risk.guard import RiskGuard


def test_can_trade_when_fresh():
    g = RiskGuard(total_capital=10_000.0)
    ok, reason = g.can_trade()
    assert ok is True
    assert reason == "允许交易"


def test_daily_loss_blocks_trade():
    g = RiskGuard(total_capital=1000.0, daily_loss_limit=0.05, max_daily_loss_usdt=50.0)
    g.record_trade("BTCUSDT", "LONG", -60.0)
    ok, reason = g.can_trade()
    assert ok is False
    assert "亏损" in reason


def test_cooldown_after_consecutive_losses():
    g = RiskGuard(
        total_capital=10_000.0,
        max_consecutive_losses=2,
        cooldown_seconds=3600,
        max_daily_trades=100,
    )
    g.record_trade("BTCUSDT", "LONG", -1.0)
    g.record_trade("BTCUSDT", "LONG", -1.0)
    ok, reason = g.can_trade()
    assert ok is False
    assert "冷静期" in reason
