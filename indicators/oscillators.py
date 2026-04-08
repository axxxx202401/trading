"""
震荡指标: RSI / MACD
"""
from __future__ import annotations


def rsi(data: list[float], period: int = 14) -> float | None:
    """
    相对强弱指标 (RSI)

    使用 Wilder 平滑法

    Args:
        data: 价格序列（从旧到新）
        period: 计算周期（默认 14）

    Returns:
        最新 RSI 值 (0-100)，数据不足返回 None
    """
    if len(data) < period + 1:
        return None

    gains = []
    losses = []
    for i in range(1, len(data)):
        change = data[i] - data[i - 1]
        gains.append(max(change, 0))
        losses.append(max(-change, 0))

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period

    if avg_loss == 0:
        return 100.0

    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


def rsi_series(data: list[float], period: int = 14) -> list[float]:
    """计算完整 RSI 序列"""
    if len(data) < period + 1:
        return []

    gains = []
    losses = []
    for i in range(1, len(data)):
        change = data[i] - data[i - 1]
        gains.append(max(change, 0))
        losses.append(max(-change, 0))

    result = [0.0] * len(data)

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    if avg_loss == 0:
        result[period] = 100.0
    else:
        result[period] = 100 - (100 / (1 + avg_gain / avg_loss))

    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        if avg_loss == 0:
            result[i + 1] = 100.0
        else:
            result[i + 1] = 100 - (100 / (1 + avg_gain / avg_loss))

    return result


def macd(
    data: list[float],
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> tuple[float, float, float] | None:
    """
    MACD 指标

    Args:
        data: 价格序列
        fast: 快线周期（默认 12）
        slow: 慢线周期（默认 26）
        signal: 信号线周期（默认 9）

    Returns:
        (DIF, DEA, MACD柱) 或 None
        DIF = EMA(fast) - EMA(slow)
        DEA = EMA(DIF, signal)
        MACD柱 = (DIF - DEA) * 2
    """
    if len(data) < slow + signal:
        return None

    multiplier_fast = 2 / (fast + 1)
    multiplier_slow = 2 / (slow + 1)
    multiplier_signal = 2 / (signal + 1)

    ema_fast = sum(data[:fast]) / fast
    ema_slow = sum(data[:slow]) / slow

    for price in data[fast:slow]:
        ema_fast = (price - ema_fast) * multiplier_fast + ema_fast

    dif_values = []

    for i in range(slow, len(data)):
        ema_fast = (data[i] - ema_fast) * multiplier_fast + ema_fast
        ema_slow = (data[i] - ema_slow) * multiplier_slow + ema_slow
        dif_values.append(ema_fast - ema_slow)

    if len(dif_values) < signal:
        return None

    dea = sum(dif_values[:signal]) / signal
    for d in dif_values[signal:]:
        dea = (d - dea) * multiplier_signal + dea

    dif = dif_values[-1]
    histogram = (dif - dea) * 2

    return dif, dea, histogram


def macd_cross(
    data: list[float],
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> str | None:
    """
    判断 MACD 金叉/死叉

    需要至少 slow + signal + 1 个数据点来比较前后两个 MACD 值

    Returns:
        "golden_cross" / "death_cross" / "none" / None
    """
    if len(data) < slow + signal + 1:
        return None

    prev = macd(data[:-1], fast, slow, signal)
    curr = macd(data, fast, slow, signal)

    if prev is None or curr is None:
        return None

    prev_dif, prev_dea, _ = prev
    curr_dif, curr_dea, _ = curr

    if prev_dif <= prev_dea and curr_dif > curr_dea:
        return "golden_cross"
    elif prev_dif >= prev_dea and curr_dif < curr_dea:
        return "death_cross"

    return "none"
