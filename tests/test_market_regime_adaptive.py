"""行情分桶分类逻辑。"""
from __future__ import annotations

from strategy.market_regime_adaptive import (
    MarketRegimeAdaptiveConfig,
    _classify_bucket,
    format_market_regime_telegram,
)


def test_classify_bucket() -> None:
    cfg = MarketRegimeAdaptiveConfig()
    assert _classify_bucket(80.0, cfg) == "high_vol"
    assert _classify_bucket(20.0, cfg) == "low_vol"
    assert _classify_bucket(50.0, cfg) == "mid"
    assert _classify_bucket(None, cfg) is None


def test_format_market_regime_telegram_non_empty() -> None:
    s = format_market_regime_telegram(
        {
            "changes": [
                {
                    "symbol": "BTCUSDT",
                    "prev_bucket": "",
                    "bucket": "high_vol",
                    "atr_pctile": 80.0,
                    "adx": 28.0,
                    "after": {
                        "stop_loss_atr_mult": 2.7,
                        "tp_ratio": 2.0,
                        "averaging_trigger_atr_mult": 0.85,
                    },
                }
            ]
        }
    )
    assert "BTCUSDT" in s
    assert "high_vol" in s
