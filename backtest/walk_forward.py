"""
走步验证（Walk-Forward）系统

将历史数据切分为滚动窗口：
- 训练窗口内做参数网格搜索
- 在紧接的测试窗口内验证最优参数
- 统计各窗口样本外表现，检测过拟合
"""
from __future__ import annotations

import itertools
import logging
from dataclasses import dataclass, field
from typing import Any

from .engine import BacktestConfig, run_backtest

logger = logging.getLogger(__name__)


@dataclass
class WalkForwardConfig:
    train_bars: int = 300
    test_bars: int = 100
    step_bars: int = 50

    param_grid: dict[str, list[Any]] = field(default_factory=lambda: {
        "entry_threshold": [3.0, 3.5, 4.0],
        "tp_ratio": [1.5, 2.0, 2.5, 3.0],
        "stop_loss_atr_mult": [1.5, 2.0, 2.5],
    })

    base_config: BacktestConfig = field(default_factory=BacktestConfig)
    optimization_metric: str = "net_pnl"


@dataclass
class WindowResult:
    window_idx: int
    train_start: int
    train_end: int
    test_start: int
    test_end: int
    best_params: dict[str, Any]
    train_summary: dict[str, Any]
    test_summary: dict[str, Any]


def _grid_combos(grid: dict[str, list[Any]]) -> list[dict[str, Any]]:
    keys = sorted(grid.keys())
    vals = [grid[k] for k in keys]
    return [dict(zip(keys, combo)) for combo in itertools.product(*vals)]


def run_walk_forward(
    opens: list[float],
    highs: list[float],
    lows: list[float],
    closes: list[float],
    volumes: list[float],
    wf_config: WalkForwardConfig | None = None,
) -> list[WindowResult]:
    if wf_config is None:
        wf_config = WalkForwardConfig()

    n = len(closes)
    min_total = wf_config.train_bars + wf_config.test_bars
    if n < min_total:
        logger.warning("数据不足: %d < %d (train+test)", n, min_total)
        return []

    combos = _grid_combos(wf_config.param_grid)
    logger.info("走步验证: %d 个窗口候选, %d 组参数组合", (n - min_total) // wf_config.step_bars + 1, len(combos))

    results: list[WindowResult] = []
    idx = 0
    start = 0

    while start + min_total <= n:
        train_end = start + wf_config.train_bars
        test_end = min(train_end + wf_config.test_bars, n)

        train_o = opens[start:train_end]
        train_h = highs[start:train_end]
        train_l = lows[start:train_end]
        train_c = closes[start:train_end]
        train_v = volumes[start:train_end]

        best_metric = float("-inf")
        best_params: dict[str, Any] = {}
        best_train_summary: dict[str, Any] = {}

        for combo in combos:
            cfg = BacktestConfig(
                initial_capital=wf_config.base_config.initial_capital,
                leverage=wf_config.base_config.leverage,
                risk_per_trade=wf_config.base_config.risk_per_trade,
                max_risk_usdt=wf_config.base_config.max_risk_usdt,
                slippage_pct=wf_config.base_config.slippage_pct,
                fee_rate=wf_config.base_config.fee_rate,
                min_bars=wf_config.base_config.min_bars,
                **combo,
            )
            res = run_backtest(train_o, train_h, train_l, train_c, train_v, cfg)
            s = res.summary()
            metric_val = s.get(wf_config.optimization_metric, 0)
            if metric_val > best_metric:
                best_metric = metric_val
                best_params = combo
                best_train_summary = s

        test_o = opens[train_end:test_end]
        test_h = highs[train_end:test_end]
        test_l = lows[train_end:test_end]
        test_c = closes[train_end:test_end]
        test_v = volumes[train_end:test_end]

        test_cfg = BacktestConfig(
            initial_capital=wf_config.base_config.initial_capital,
            leverage=wf_config.base_config.leverage,
            risk_per_trade=wf_config.base_config.risk_per_trade,
            max_risk_usdt=wf_config.base_config.max_risk_usdt,
            slippage_pct=wf_config.base_config.slippage_pct,
            fee_rate=wf_config.base_config.fee_rate,
            min_bars=min(wf_config.base_config.min_bars, len(test_c) - 2),
            **best_params,
        )
        test_res = run_backtest(test_o, test_h, test_l, test_c, test_v, test_cfg)
        test_summary = test_res.summary()

        wr = WindowResult(
            window_idx=idx,
            train_start=start,
            train_end=train_end,
            test_start=train_end,
            test_end=test_end,
            best_params=best_params,
            train_summary=best_train_summary,
            test_summary=test_summary,
        )
        results.append(wr)
        logger.info(
            "Window %d: best=%s train_net=%.2f test_net=%.2f",
            idx, best_params, best_train_summary.get("net_pnl", 0), test_summary.get("net_pnl", 0),
        )

        idx += 1
        start += wf_config.step_bars

    return results


def walk_forward_summary(windows: list[WindowResult]) -> dict[str, Any]:
    """汇总走步验证结果。"""
    if not windows:
        return {"error": "no windows"}

    test_pnls = [w.test_summary.get("net_pnl", 0) for w in windows]
    train_pnls = [w.train_summary.get("net_pnl", 0) for w in windows]
    test_wrs = [w.test_summary.get("win_rate", 0) for w in windows]

    avg_test_pnl = sum(test_pnls) / len(test_pnls)
    avg_train_pnl = sum(train_pnls) / len(train_pnls)
    overfit_ratio = avg_test_pnl / avg_train_pnl if avg_train_pnl != 0 else 0

    from collections import Counter
    param_freq: Counter = Counter()
    for w in windows:
        for k, v in w.best_params.items():
            param_freq[f"{k}={v}"] += 1

    return {
        "total_windows": len(windows),
        "avg_test_net_pnl": round(avg_test_pnl, 2),
        "avg_train_net_pnl": round(avg_train_pnl, 2),
        "overfit_ratio": round(overfit_ratio, 3),
        "avg_test_win_rate": round(sum(test_wrs) / len(test_wrs), 2),
        "profitable_test_windows": sum(1 for p in test_pnls if p > 0),
        "param_frequency": dict(param_freq.most_common(10)),
        "recommended_params": windows[-1].best_params if windows else {},
    }
