"""
均线指标: EMA / SMA
"""
from __future__ import annotations


def sma(data: list[float], period: int) -> float | None:
    """
    简单移动平均线

    Args:
        data: 价格序列（从旧到新）
        period: 周期

    Returns:
        最新的 SMA 值，数据不足时返回 None
    """
    if len(data) < period:
        return None
    return sum(data[-period:]) / period


def ema(data: list[float], period: int) -> float | None:
    """
    指数移动平均线

    使用完整序列计算，返回最新值
    """
    if len(data) < period:
        return None

    multiplier = 2 / (period + 1)
    result = sum(data[:period]) / period

    for price in data[period:]:
        result = (price - result) * multiplier + result

    return result


def ema_series(data: list[float], period: int) -> list[float]:
    """
    计算完整 EMA 序列

    Returns:
        与 data 等长的 EMA 序列（前 period-1 个为 NaN 用 0.0 占位）
    """
    if len(data) < period:
        return []

    multiplier = 2 / (period + 1)
    result = [0.0] * len(data)

    result[period - 1] = sum(data[:period]) / period

    for i in range(period, len(data)):
        result[i] = (data[i] - result[i - 1]) * multiplier + result[i - 1]

    return result
