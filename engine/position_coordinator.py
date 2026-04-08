"""持仓协调器 — 防止不同策略在同一币种上开对冲仓位。

turbo 策略使用双向持仓模式，同一品种可同时持有 LONG / SHORT，
锁 key 变为 ``BTCUSDT:LONG`` / ``BTCUSDT:SHORT``，互不冲突。
"""
from __future__ import annotations

from engine.logging_bootstrap import get_main_logger

logger = get_main_logger()


def _lock_key(symbol: str, position_side: str | None = None) -> str:
    if position_side and position_side.upper() in ("LONG", "SHORT"):
        return f"{symbol}:{position_side.upper()}"
    return symbol


class PositionCoordinator:
    def __init__(self) -> None:
        self._occupied: dict[str, str] = {}

    def is_occupied_by_other(
        self,
        symbol: str,
        strategy_name: str,
        *,
        position_side: str | None = None,
    ) -> bool:
        key = _lock_key(symbol, position_side)
        owner = self._occupied.get(key)
        if owner is not None and owner != strategy_name:
            return True
        if position_side:
            plain = self._occupied.get(symbol)
            if plain is not None and plain != strategy_name:
                return True
        return False

    def occupy(
        self,
        symbol: str,
        strategy_name: str,
        *,
        position_side: str | None = None,
    ) -> None:
        key = _lock_key(symbol, position_side)
        self._occupied[key] = strategy_name
        logger.info("持仓锁定: %s → %s", key, strategy_name)

    def release(self, symbol: str, *, position_side: str | None = None) -> None:
        key = _lock_key(symbol, position_side)
        removed = self._occupied.pop(key, None)
        if removed:
            logger.info("持仓释放: %s (was %s)", key, removed)

    @property
    def occupied_symbols(self) -> dict[str, str]:
        return dict(self._occupied)
