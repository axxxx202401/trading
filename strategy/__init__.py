"""
多因子策略引擎
"""
from __future__ import annotations

from .factors import (
    MarketStructureFactor,
    MomentumFactor,
    SentimentFactor,
    TrendFactor,
    VolatilityFactor,
    VolumeFactor,
)
from .profile import (
    TradingProfile,
    load_profiles,
    load_profiles_from_cfg,
    symbols_universe,
    trading_profile_to_template_params,
)
from .scorer import MultiFactorScorer
from .signal import Signal, SignalType

__all__ = [
    "MarketStructureFactor",
    "MomentumFactor",
    "MultiFactorScorer",
    "SentimentFactor",
    "Signal",
    "SignalType",
    "TradingProfile",
    "TrendFactor",
    "VolatilityFactor",
    "VolumeFactor",
    "load_profiles",
    "load_profiles_from_cfg",
    "symbols_universe",
    "trading_profile_to_template_params",
]
