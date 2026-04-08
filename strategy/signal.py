"""
交易信号定义
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class SignalType(Enum):
    STRONG_LONG = "STRONG_LONG"
    LONG = "LONG"
    WAIT = "WAIT"
    SHORT = "SHORT"
    STRONG_SHORT = "STRONG_SHORT"


@dataclass
class Signal:
    """交易信号"""
    symbol: str
    signal_type: SignalType
    score: float
    timestamp: float = 0.0
    price: float = 0.0
    details: dict[str, float] = field(default_factory=dict)
    reason: str = ""

    @property
    def is_long(self) -> bool:
        return self.signal_type in (SignalType.LONG, SignalType.STRONG_LONG)

    @property
    def is_short(self) -> bool:
        return self.signal_type in (SignalType.SHORT, SignalType.STRONG_SHORT)

    @property
    def is_wait(self) -> bool:
        return self.signal_type == SignalType.WAIT

    @property
    def is_strong(self) -> bool:
        return self.signal_type in (SignalType.STRONG_LONG, SignalType.STRONG_SHORT)

    @property
    def direction(self) -> str:
        if self.is_long:
            return "LONG"
        elif self.is_short:
            return "SHORT"
        return "WAIT"

    def __str__(self) -> str:
        return (
            f"Signal({self.symbol} | {self.signal_type.value} | "
            f"score={self.score:+.1f} | price={self.price:.2f})"
        )
