"""
品种间相关性管理

计算品种间滚动相关系数，高相关时限制同向持仓。
防止在 BTC/ETH/SOL 同时做多导致"假分散"风险集中。
"""
from __future__ import annotations

import logging
import time

logger = logging.getLogger(__name__)

# 经验性高相关品种对（可动态更新）
DEFAULT_CORRELATED_GROUPS = [
    {"BTCUSDT", "ETHUSDT"},
    {"ETHUSDT", "SOLUSDT"},
    {"BTCUSDT", "SOLUSDT"},
]


def rolling_correlation(
    series_a: list[float],
    series_b: list[float],
    window: int = 30,
) -> float | None:
    """计算两个收盘价序列的滚动 Pearson 相关系数。"""
    n = min(len(series_a), len(series_b))
    if n < window + 1:
        return None

    returns_a = [series_a[i] / series_a[i - 1] - 1 for i in range(n - window, n)]
    returns_b = [series_b[i] / series_b[i - 1] - 1 for i in range(n - window, n)]

    mean_a = sum(returns_a) / len(returns_a)
    mean_b = sum(returns_b) / len(returns_b)

    cov = sum((a - mean_a) * (b - mean_b) for a, b in zip(returns_a, returns_b)) / len(returns_a)
    std_a = (sum((a - mean_a) ** 2 for a in returns_a) / len(returns_a)) ** 0.5
    std_b = (sum((b - mean_b) ** 2 for b in returns_b) / len(returns_b)) ** 0.5

    if std_a < 1e-12 or std_b < 1e-12:
        return None

    return cov / (std_a * std_b)


class CorrelationManager:
    """
    管理品种间相关性：
    - 缓存滚动相关系数
    - 检查新开仓是否会导致高相关同向持仓过多
    """

    def __init__(
        self,
        correlation_threshold: float = 0.7,
        max_correlated_same_dir: int = 2,
        cache_ttl_sec: float = 3600.0,
        window: int = 30,
    ):
        self.threshold = correlation_threshold
        self.max_same_dir = max_correlated_same_dir
        self.cache_ttl = cache_ttl_sec
        self.window = window

        self._corr_cache: dict[tuple[str, str], tuple[float, float]] = {}
        self._close_series: dict[str, list[float]] = {}

    def update_closes(self, symbol: str, closes: list[float]) -> None:
        """更新品种的收盘价序列（供计算相关系数）。"""
        self._close_series[symbol] = closes

    def get_correlation(self, sym_a: str, sym_b: str) -> float | None:
        """获取两品种的滚动相关系数（有缓存）。"""
        key = tuple(sorted([sym_a, sym_b]))
        now = time.time()

        cached = self._corr_cache.get(key)
        if cached and (now - cached[1]) < self.cache_ttl:
            return cached[0]

        series_a = self._close_series.get(sym_a)
        series_b = self._close_series.get(sym_b)
        if not series_a or not series_b:
            return None

        corr = rolling_correlation(series_a, series_b, self.window)
        if corr is not None:
            self._corr_cache[key] = (corr, now)
        return corr

    def can_open_position(
        self,
        symbol: str,
        direction: str,
        current_positions: dict[str, str],
    ) -> tuple[bool, str]:
        """
        检查是否允许在 symbol 上开 direction 仓位。

        current_positions: {symbol: direction} 当前持仓映射

        返回 (允许, 原因)
        """
        if not current_positions:
            return True, "无持仓"

        same_dir_correlated = 0
        high_corr_symbols: list[str] = []

        for held_sym, held_dir in current_positions.items():
            if held_sym == symbol:
                continue
            if held_dir != direction:
                continue

            corr = self.get_correlation(symbol, held_sym)
            if corr is not None and corr >= self.threshold:
                same_dir_correlated += 1
                high_corr_symbols.append(f"{held_sym}(ρ={corr:.2f})")

        if same_dir_correlated >= self.max_same_dir:
            msg = (
                f"{symbol} {direction} 被拒: 已有 {same_dir_correlated} 个"
                f"高相关同向持仓 [{', '.join(high_corr_symbols)}]"
            )
            logger.warning(msg)
            return False, msg

        return True, "相关性检查通过"

    def correlation_matrix(self) -> dict[str, dict[str, float | None]]:
        """返回所有已知品种的相关系数矩阵。"""
        symbols = sorted(self._close_series.keys())
        matrix: dict[str, dict[str, float | None]] = {}
        for a in symbols:
            matrix[a] = {}
            for b in symbols:
                if a == b:
                    matrix[a][b] = 1.0
                else:
                    matrix[a][b] = self.get_correlation(a, b)
        return matrix
