"""信号类型与属性。"""
from __future__ import annotations

from strategy.signal import Signal, SignalType


def test_signal_direction_flags():
    s = Signal(
        symbol="BTCUSDT",
        signal_type=SignalType.STRONG_LONG,
        score=7.0,
    )
    assert s.is_long is True
    assert s.is_short is False

    w = Signal(symbol="ETHUSDT", signal_type=SignalType.WAIT, score=0.0)
    assert w.is_wait is True
