"""指标库：均线纯函数（无 IO）。"""
from __future__ import annotations

from indicators import ema, sma


def test_sma_simple():
    assert sma([1.0, 2.0, 3.0], 3) == 2.0
    assert sma([10.0], 2) is None


def test_ema_last_value_monotonic_uptrend():
    data = [1.0, 2.0, 3.0, 4.0, 5.0]
    out = ema(data, 3)
    assert out is not None
    # 末根收盘价为 5，EMA(3) 应落在 (3, 5] 且不低于前一根附近
    assert 3.0 < out <= 5.0
