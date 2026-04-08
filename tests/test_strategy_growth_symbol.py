"""按合约子增量（per_symbol_growth）。"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from strategy.strategy_growth import (
    GrowthConfig,
    _per_strategy_symbol_close_stats,
    get_symbol_deltas_for_strategies,
    run_growth_tick,
)


def test_per_strategy_symbol_stats() -> None:
    rows = [
        {
            "strategy": "S",
            "symbol": "ETHUSDT",
            "event": "CLOSE_FULL",
            "pnl_usdt_est": "-1",
            "reason": "x",
        },
        {
            "strategy": "S",
            "symbol": "ethusdt",
            "event": "CLOSE_FULL",
            "pnl_usdt_est": "2",
            "reason": "x",
        },
    ]
    st = _per_strategy_symbol_close_stats(rows)
    assert ("S", "ETHUSDT") in st


def test_symbol_layer_bump(tmp_path: Path) -> None:
    strat = "Swing"
    sym = "BTCUSDT"
    rows: list[dict] = []
    for _ in range(16):
        rows.append(
            {
                "strategy": strat,
                "symbol": sym,
                "event": "CLOSE_FULL",
                "pnl_usdt_est": "-1",
                "reason": "x",
            }
        )
    for _ in range(4):
        rows.append(
            {
                "strategy": strat,
                "symbol": sym,
                "event": "CLOSE_FULL",
                "pnl_usdt_est": "1",
                "reason": "x",
            }
        )

    cfg = GrowthConfig(
        enabled=True,
        min_close_trades=30,
        per_symbol_growth_enabled=True,
        min_close_trades_per_symbol=12,
        win_rate_floor_pct=40.0,
        win_rate_ceiling_pct=55.0,
        symbol_bump=0.08,
        max_symbol_delta_abs=0.3,
        state_path=str(tmp_path / "sg.json"),
    )

    with patch(
        "engine.trade_journal_pg.fetch_journal_rows_for_analytics",
        return_value=rows,
    ):
        summary = run_growth_tick(cfg, [strat])

    assert summary.get("symbol_changes")
    sc = summary["symbol_changes"][0]
    assert sc["symbol"] == sym
    assert sc["delta_after"] > sc["delta_before"]

    loaded = get_symbol_deltas_for_strategies(cfg.state_path, [strat])
    assert loaded[strat][sym] != 0.0
