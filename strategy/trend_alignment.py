"""
顺势过滤：只在价格与主周期均线同向时开仓（经典趋势跟随假设，减少逆势亏损单）。

- 做多：收盘价 > SMA(period)
- 做空：收盘价 < SMA(period)
"""
from __future__ import annotations

from indicators.moving_average import sma


def passes_ma_trend_filter(
    closes: list[float],
    direction: str,
    ma_period: int = 50,
) -> bool | None:
    """
    Returns:
        True  / False — 是否通过过滤
        None — K 线不足，调用方可选择「不拦截」或「保守跳过」
    """
    m = sma(closes, ma_period)
    if m is None:
        return None
    last = closes[-1]
    if direction == "LONG":
        return last > m
    if direction == "SHORT":
        return last < m
    return False
