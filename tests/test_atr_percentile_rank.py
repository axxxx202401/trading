"""atr_ratio_percentile_rank 边界与单调性（不拉行情）。"""
from __future__ import annotations

from indicators.trend import atr_ratio_percentile_rank


def test_atr_rank_returns_bounded_percentile() -> None:
    n = 90
    close = [100.0 + i * 0.05 for i in range(n)]
    high = [c + 1.2 for c in close]
    low = [c - 1.2 for c in close]
    pct, last_pct = atr_ratio_percentile_rank(high, low, close, 14)
    assert pct is not None and 0.0 <= pct <= 100.0
    assert last_pct is not None and last_pct > 0


def test_atr_rank_short_series_returns_none() -> None:
    close = [100.0] * 10
    high = [c + 1 for c in close]
    low = [c - 1 for c in close]
    pct, last_pct = atr_ratio_percentile_rank(high, low, close, 14)
    assert pct is None and last_pct is None
