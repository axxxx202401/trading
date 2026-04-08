"""市场状态机 — 5 种状态识别 + 参数自动映射。

升级自 `market_regime_adaptive`（仅做 ATR 分桶），
增加 ADX 趋势强弱、BB squeeze 检测、形成完整状态机。

五种状态：
- STRONG_TREND：强趋势（ADX>30 且 ATR 高位）
- WEAK_TREND：弱趋势（ADX 中等）
- RANGE：区间震荡（ADX<20 且 ATR 中低位）
- HIGH_VOL：高波动（ATR 极高但无明确趋势）
- SQUEEZE：挤压蓄力（BB squeeze 触发）
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

logger = logging.getLogger(__name__)


class MarketState(str, Enum):
    """市场状态枚举。"""
    STRONG_TREND = "strong_trend"
    WEAK_TREND = "weak_trend"
    RANGE = "range"
    HIGH_VOL = "high_vol"
    SQUEEZE = "squeeze"


@dataclass
class StateParams:
    """每种状态对应的参数调整规则。"""
    entry_threshold_adj: float = 0.0
    sl_atr_mult_factor: float = 1.0
    tp_ratio_factor: float = 1.0
    position_size_factor: float = 1.0
    description: str = ""


DEFAULT_STATE_PARAMS: dict[MarketState, StateParams] = {
    MarketState.STRONG_TREND: StateParams(
        entry_threshold_adj=-0.3,
        sl_atr_mult_factor=1.15,
        tp_ratio_factor=1.3,
        position_size_factor=1.1,
        description="强趋势：放宽入场、扩止损、拉高盈亏比",
    ),
    MarketState.WEAK_TREND: StateParams(
        entry_threshold_adj=0.0,
        sl_atr_mult_factor=1.0,
        tp_ratio_factor=1.0,
        position_size_factor=1.0,
        description="弱趋势：使用默认参数",
    ),
    MarketState.RANGE: StateParams(
        entry_threshold_adj=0.5,
        sl_atr_mult_factor=0.85,
        tp_ratio_factor=0.8,
        position_size_factor=0.8,
        description="区间震荡：收紧入场、缩止损/止盈、降仓位",
    ),
    MarketState.HIGH_VOL: StateParams(
        entry_threshold_adj=1.0,
        sl_atr_mult_factor=1.25,
        tp_ratio_factor=0.9,
        position_size_factor=0.6,
        description="高波动：大幅收紧入场、扩止损、降仓位",
    ),
    MarketState.SQUEEZE: StateParams(
        entry_threshold_adj=0.2,
        sl_atr_mult_factor=0.9,
        tp_ratio_factor=1.5,
        position_size_factor=0.9,
        description="挤压蓄力：小幅收紧入场、放大盈亏比等待突破",
    ),
}


@dataclass
class MarketStateMachineConfig:
    """状态机配置参数。"""
    enabled: bool = True
    adx_strong_threshold: float = 30.0
    adx_weak_threshold: float = 20.0
    atr_pctile_high: float = 75.0
    atr_pctile_low: float = 25.0
    squeeze_enabled: bool = True
    state_params: dict[MarketState, StateParams] = field(
        default_factory=lambda: dict(DEFAULT_STATE_PARAMS)
    )

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> MarketStateMachineConfig:
        """从字典构建配置。"""
        if not raw:
            return cls()
        kw: dict[str, Any] = {}
        for f in (
            "enabled", "adx_strong_threshold", "adx_weak_threshold",
            "atr_pctile_high", "atr_pctile_low", "squeeze_enabled",
        ):
            if f in raw:
                kw[f] = raw[f]
        return cls(**kw)


def classify_market_state(
    adx_val: float | None,
    atr_pctile: float | None,
    bb_squeeze: bool | None,
    cfg: MarketStateMachineConfig,
) -> MarketState:
    """根据指标组合判定市场状态。"""
    if cfg.squeeze_enabled and bb_squeeze is True:
        return MarketState.SQUEEZE

    adx = adx_val if adx_val is not None else 20.0
    atr_p = atr_pctile if atr_pctile is not None else 50.0

    if adx >= cfg.adx_strong_threshold and atr_p >= cfg.atr_pctile_low:
        return MarketState.STRONG_TREND

    if atr_p >= cfg.atr_pctile_high and adx < cfg.adx_strong_threshold:
        return MarketState.HIGH_VOL

    if adx < cfg.adx_weak_threshold and atr_p < cfg.atr_pctile_high:
        return MarketState.RANGE

    return MarketState.WEAK_TREND


def get_state_params(
    state: MarketState,
    cfg: MarketStateMachineConfig,
) -> StateParams:
    """获取状态对应的参数调整。"""
    return cfg.state_params.get(state, DEFAULT_STATE_PARAMS[state])


class MarketStateMachine:
    """市场状态机实例 — 跟踪状态转换并提供参数调整。"""

    def __init__(self, cfg: MarketStateMachineConfig | None = None):
        self.cfg = cfg or MarketStateMachineConfig()
        self._states: dict[str, MarketState] = {}
        self._last_change: dict[str, datetime] = {}

    def update(
        self,
        symbol: str,
        adx_val: float | None,
        atr_pctile: float | None,
        bb_squeeze: bool | None = None,
    ) -> tuple[MarketState, bool]:
        """更新某品种的市场状态，返回 (当前状态, 是否发生变化)。"""
        if not self.cfg.enabled:
            return MarketState.WEAK_TREND, False

        new_state = classify_market_state(adx_val, atr_pctile, bb_squeeze, self.cfg)
        prev = self._states.get(symbol)
        changed = prev != new_state

        if changed:
            self._states[symbol] = new_state
            self._last_change[symbol] = datetime.now(timezone.utc)
            logger.info(
                "[状态机] %s: %s → %s (ADX=%.1f, ATR分位=%.1f, squeeze=%s)",
                symbol,
                prev.value if prev else "init",
                new_state.value,
                adx_val or 0,
                atr_pctile or 0,
                bb_squeeze,
            )

        return new_state, changed

    def get_params(self, symbol: str) -> StateParams:
        """获取品种当前状态对应的参数调整。"""
        state = self._states.get(symbol, MarketState.WEAK_TREND)
        return get_state_params(state, self.cfg)

    def get_state(self, symbol: str) -> MarketState:
        """获取品种当前市场状态。"""
        return self._states.get(symbol, MarketState.WEAK_TREND)

    def all_states(self) -> dict[str, str]:
        """返回所有品种的状态快照。"""
        return {s: st.value for s, st in self._states.items()}

    def format_telegram_message(self, changes: list[dict]) -> str:
        """格式化状态变化为 Telegram 消息。"""
        if not changes:
            return ""
        lines = ["🔄 市场状态变化", ""]
        for c in changes:
            sym = c.get("symbol", "?")
            prev = c.get("prev", "init")
            curr = c.get("current", "?")
            params = c.get("params", {})
            desc = params.get("description", "")
            lines.append(f"• {sym}: {prev} → {curr}")
            if desc:
                lines.append(f"  {desc}")
            lines.append("")
        return "\n".join(lines).strip()[:4090]
