"""成交量指标"""
from __future__ import annotations


def volume_ma(volumes: list[float], period: int = 20) -> float | None:
    if len(volumes) < period:
        return None
    return sum(volumes[-period:]) / period


def volume_ratio(volumes: list[float], period: int = 20) -> float | None:
    """量比 = 当前成交量 / MA(period)"""
    ma = volume_ma(volumes, period)
    if ma is None or ma == 0:
        return None
    return volumes[-1] / ma


def consecutive_shrink_count(volumes: list[float], period: int = 20) -> int:
    """从最新 K 线向前数，连续低于 MA 的 K 线根数。"""
    ma = volume_ma(volumes, period)
    if ma is None or ma == 0:
        return 0
    count = 0
    for v in reversed(volumes):
        if v < ma * 0.7:
            count += 1
        else:
            break
    return count


def volume_price_divergence(
    closes: list[float],
    volumes: list[float],
    lookback: int = 5,
) -> float:
    """量价背离度：近 lookback 根 K 线中价格方向与量变方向不一致的程度。

    返回值 > 0 表示价涨量缩（顶背离倾向），< 0 表示价跌量缩（底背离倾向），
    绝对值越大背离越明显。
    """
    n = min(lookback, len(closes) - 1, len(volumes) - 1)
    if n < 2:
        return 0.0
    price_delta = closes[-1] - closes[-n]
    vol_start = sum(volumes[-n - 1 : -n + max(n // 2, 1)]) or 1.0
    vol_end = sum(volumes[-max(n // 2, 1) :]) or 1.0
    vol_change = (vol_end - vol_start) / vol_start

    if price_delta > 0 and vol_change < -0.15:
        return price_delta / (abs(closes[-n]) or 1.0)
    if price_delta < 0 and vol_change < -0.15:
        return price_delta / (abs(closes[-n]) or 1.0)
    return 0.0
