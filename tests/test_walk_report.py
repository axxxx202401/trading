"""walk_report 纯字典与 Markdown（不拉 K 线）。"""
from __future__ import annotations

from backtest.walk_report import build_report_dict, report_to_markdown


def test_build_and_markdown() -> None:
    ins = {
        "symbol": "BTCUSDT",
        "interval": "1h",
        "bars": 200,
        "distribution": {"WAIT": 100, "LONG": 50, "SHORT": 50},
    }
    oos = {
        "symbol": "BTCUSDT",
        "interval": "1h",
        "bars": 50,
        "distribution": {"WAIT": 30, "LONG": 10, "SHORT": 10},
    }
    r = build_report_dict(ins, oos, oos_note="最近 7 天")
    assert r["schema_version"] == 1
    assert r["in_sample"]["symbol"] == "BTCUSDT"
    assert "out_of_sample" in r
    md = report_to_markdown(r)
    assert "样本内" in md and "样本外" in md and "BTCUSDT" in md
