"""llm.synthetic_market_sample 规则合成。"""
from __future__ import annotations

from llm.synthetic_market_sample import (
    build_user_message,
    summarize_kline_rows,
    synthetic_assistant_json,
)


def test_summarize_empty():
    assert summarize_kline_rows(None, "1h")["bars"] == 0


def test_synthetic_assistant_json_shape():
    snaps = {
        "1h": {"window_return_pct": 1.2, "range_pct": 2.0},
        "4h": {"window_return_pct": 0.5},
        "1d": {"window_return_pct": -0.3},
    }
    raw = synthetic_assistant_json("BTCUSDT", snaps)
    import json

    o = json.loads(raw)
    assert "echo" in o and o["echo"]["symbol"] == "BTCUSDT"
    assert "summary_zh" in o


def test_build_user_message():
    u = build_user_message(
        "ETHUSDT",
        "2026-01-01T00:00:00Z",
        {"1h": {"bars": 10}},
    )
    assert "ETHUSDT" in u and "historical_market_snapshot" in u
