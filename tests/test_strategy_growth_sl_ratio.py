"""P1-3：止损类 reason 占亏损比例 → 额外收紧（可关）。"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from strategy.strategy_growth import (
    GrowthConfig,
    _stop_like_loss_count,
    run_growth_tick,
)


def test_stop_like_loss_count_basic() -> None:
    rows = [
        {
            "strategy": "A",
            "event": "CLOSE_FULL",
            "pnl_usdt_est": "-1",
            "reason": "STOP_LOSS_HIT",
        },
        {
            "strategy": "A",
            "event": "CLOSE_FULL",
            "pnl_usdt_est": "-2",
            "reason": "timeout",
        },
        {
            "strategy": "B",
            "event": "CLOSE_FULL",
            "pnl_usdt_est": "-1",
            "reason": "STOP",
        },
    ]
    assert _stop_like_loss_count(rows, "A", ["stop_loss"]) == 1
    assert _stop_like_loss_count(rows, "A", ["timeout"]) == 1


def test_sl_ratio_bump_without_win_rate_trigger(tmp_path: Path) -> None:
    """胜率居中 → 无 bump_low_winrate；止损类亏损占比高 → bump_sl_share（抬高 pf_ceiling 避免叠 relax_high_pf）。"""
    strat = "Swing"
    rows: list[dict] = []
    for _ in range(9):
        rows.append(
            {
                "strategy": strat,
                "event": "CLOSE_FULL",
                "pnl_usdt_est": "10",
                "reason": "tp",
            }
        )
    for _ in range(8):
        rows.append(
            {
                "strategy": strat,
                "event": "CLOSE_FULL",
                "pnl_usdt_est": "-5",
                "reason": "STOP_LOSS",
            }
        )
    rows.append(
        {
            "strategy": strat,
            "event": "CLOSE_FULL",
            "pnl_usdt_est": "-1",
            "reason": "other_loss",
        }
    )

    cfg = GrowthConfig(
        enabled=True,
        min_close_trades=12,
        # 样本胜率 50%、PF≈2.2：默认 pf_ceiling=1.5 会触发 relax_high_pf，与本测「只验止损占比」无关，故抬高 ceiling
        pf_ceiling=10.0,
        stop_loss_ratio_trigger_enabled=True,
        min_losses_for_sl_ratio=5,
        stop_loss_share_floor_pct=50.0,
        stop_loss_extra_bump=0.05,
        state_path=str(tmp_path / "sg.json"),
    )

    with patch(
        "engine.trade_journal_pg.fetch_journal_rows_for_analytics",
        return_value=rows,
    ):
        summary = run_growth_tick(cfg, [strat])

    assert len(summary["changes"]) == 1
    c = summary["changes"][0]
    assert c["reason"] == "bump_sl_share(89%)"
    assert c["delta_before"] == 0.0
    assert abs(c["delta_after"] - 0.05) < 1e-6
    assert c.get("sl_loss_share_pct") == round(800.0 / 9, 2)


def test_growth_config_from_yaml_substrings() -> None:
    raw = {
        "stop_loss_reason_substrings": ["foo", "bar"],
        "stop_loss_ratio_trigger_enabled": True,
    }
    g = GrowthConfig.from_yaml_dict(raw)
    assert g.stop_loss_reason_substrings == ["foo", "bar"]
    assert g.stop_loss_ratio_trigger_enabled is True
