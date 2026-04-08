"""趋势指标: ADX / ATR / Bollinger Squeeze"""
from __future__ import annotations


def _true_range(high: list[float], low: list[float], close: list[float]) -> list[float]:
    """计算 True Range 序列"""
    tr = []
    for i in range(1, len(high)):
        tr1 = high[i] - low[i]
        tr2 = abs(high[i] - close[i - 1])
        tr3 = abs(low[i] - close[i - 1])
        tr.append(max(tr1, tr2, tr3))
    return tr


def atr(
    high: list[float],
    low: list[float],
    close: list[float],
    period: int = 14,
) -> float | None:
    """
    平均真实波幅 (ATR)

    Args:
        high: 最高价序列
        low: 最低价序列
        close: 收盘价序列
        period: 计算周期

    Returns:
        最新 ATR 值
    """
    if len(high) < period + 1:
        return None

    tr = _true_range(high, low, close)

    atr_val = sum(tr[:period]) / period
    for i in range(period, len(tr)):
        atr_val = (atr_val * (period - 1) + tr[i]) / period

    return atr_val


def atr_series(
    high: list[float],
    low: list[float],
    close: list[float],
    period: int = 14,
) -> list[float]:
    """计算完整 ATR 序列"""
    if len(high) < period + 1:
        return []

    tr = _true_range(high, low, close)
    result = [0.0] * (period)

    atr_val = sum(tr[:period]) / period
    result.append(atr_val)

    for i in range(period, len(tr)):
        atr_val = (atr_val * (period - 1) + tr[i]) / period
        result.append(atr_val)

    return result


def atr_ratio_percentile_rank(
    high: list[float],
    low: list[float],
    close: list[float],
    period: int = 14,
) -> tuple[float | None, float | None]:
    """
    在窗口内对每个已闭合 bar 计算 ATR/close，再看**最后一根**的 ATR/close 在该分布中的分位（0～100）。
    返回 (percentile, last_atr_over_close_pct)；数据不足时 (None, None)。
    """
    n = len(close)
    if n < period + 2:
        return None, None
    ratios: list[float] = []
    for end in range(period, n):
        a = atr(high[: end + 1], low[: end + 1], close[: end + 1], period)
        if a is None or close[end] == 0:
            continue
        ratios.append(a / close[end])
    if not ratios:
        return None, None
    last_a = atr(high, low, close, period)
    if last_a is None or close[-1] == 0:
        return None, None
    last_r = last_a / close[-1]
    sorted_r = sorted(ratios)
    # 不大于 last_r 的比例 → 经验分位
    cnt = sum(1 for x in sorted_r if x <= last_r + 1e-12)
    pct = 100.0 * cnt / len(sorted_r)
    return round(pct, 2), round(last_r * 100.0, 6)


def adx(
    high: list[float],
    low: list[float],
    close: list[float],
    period: int = 14,
) -> tuple[float, float, float] | None:
    """
    平均趋向指标 (ADX)

    Args:
        high: 最高价序列
        low: 最低价序列
        close: 收盘价序列
        period: 计算周期

    Returns:
        (ADX, +DI, -DI) 或 None
    """
    n = len(high)
    if n < period * 2 + 1:
        return None

    tr = _true_range(high, low, close)

    plus_dm = []
    minus_dm = []
    for i in range(1, n):
        up_move = high[i] - high[i - 1]
        down_move = low[i - 1] - low[i]

        if up_move > down_move and up_move > 0:
            plus_dm.append(up_move)
        else:
            plus_dm.append(0.0)

        if down_move > up_move and down_move > 0:
            minus_dm.append(down_move)
        else:
            minus_dm.append(0.0)

    smoothed_tr = sum(tr[:period])
    smoothed_plus = sum(plus_dm[:period])
    smoothed_minus = sum(minus_dm[:period])

    dx_values = []

    for i in range(period, len(tr)):
        smoothed_tr = smoothed_tr - smoothed_tr / period + tr[i]
        smoothed_plus = smoothed_plus - smoothed_plus / period + plus_dm[i]
        smoothed_minus = smoothed_minus - smoothed_minus / period + minus_dm[i]

        if smoothed_tr == 0:
            continue

        plus_di = 100 * smoothed_plus / smoothed_tr
        minus_di = 100 * smoothed_minus / smoothed_tr

        di_sum = plus_di + minus_di
        if di_sum == 0:
            dx_values.append(0.0)
        else:
            dx_values.append(100 * abs(plus_di - minus_di) / di_sum)

    if len(dx_values) < period:
        return None

    adx_val = sum(dx_values[:period]) / period
    for dx in dx_values[period:]:
        adx_val = (adx_val * (period - 1) + dx) / period

    if smoothed_tr == 0:
        return adx_val, 0.0, 0.0

    plus_di = 100 * smoothed_plus / smoothed_tr
    minus_di = 100 * smoothed_minus / smoothed_tr

    return adx_val, plus_di, minus_di


def bollinger_squeeze(
    close: list[float],
    bb_period: int = 20,
    bb_mult: float = 2.0,
    kc_period: int = 20,
    kc_mult: float = 1.5,
) -> tuple[bool, float] | None:
    """Bollinger Squeeze: BB 内嵌于 Keltner Channel 时波动率收缩，预示即将爆发。

    返回 (is_squeeze, squeeze_ratio)：
    - is_squeeze: 布林带宽度 < Keltner 通道宽度
    - squeeze_ratio: BB_width / KC_width（越小越窄，能量越集中）
    数据不足返回 None。
    """
    n = len(close)
    need = max(bb_period, kc_period) + 1
    if n < need:
        return None

    sma = sum(close[-bb_period:]) / bb_period
    variance = sum((c - sma) ** 2 for c in close[-bb_period:]) / bb_period
    bb_half = bb_mult * (variance ** 0.5)

    tr_vals: list[float] = []
    for i in range(-kc_period + 1, 0):
        tr_vals.append(abs(close[i] - close[i - 1]))
    if not tr_vals:
        return None
    avg_tr = sum(tr_vals) / len(tr_vals)
    kc_half = kc_mult * avg_tr

    if kc_half == 0:
        return None

    ratio = bb_half / kc_half
    return (ratio < 1.0, round(ratio, 4))
