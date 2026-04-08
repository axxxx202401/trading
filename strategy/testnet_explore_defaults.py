"""
测试网探索：与 profile.TradingProfile.swing/scalp 默认一致的合并补丁，用于写入 PostgreSQL 模板。

主网实盘请将 ``require_full_extra_inputs``、``use_trend_alignment``、门槛等改回更保守的值
（可在 Web 策略库或 YAML 中覆盖）。

合并方式：与现有 ``strategy_templates.params`` 深合并，不删除未列出的键。
"""
from __future__ import annotations

from typing import Any

# 与 strategy/profile.py 中 swing()/scalp() 保持同步（便于脚本与文档对照）
SWING_EXPLORE: dict[str, Any] = {
    "entry_threshold": 3.0,
    "strong_threshold": 5.0,
    "scan_interval": 75,
    "min_tp1_profit_fee_mult": 4.0,
    "min_order_notional_usdt": 28.0,
    "use_trend_alignment": False,
    "require_full_extra_inputs": False,
    "require_confirm_not_wait": False,
    "min_adx_for_entry": 0.0,
    "require_trend_momentum_same_sign": False,
    "require_di_matches_signal": False,
}

SCALP_EXPLORE: dict[str, Any] = {
    "entry_threshold": 2.6,
    "strong_threshold": 4.0,
    "scan_interval": 45,
    "min_tp1_profit_fee_mult": 3.5,
    "min_order_notional_usdt": 24.0,
    "max_daily_trades": 8,
    "use_trend_alignment": False,
    "require_full_extra_inputs": False,
    "require_confirm_not_wait": False,
    "min_adx_for_entry": 0.0,
    "require_trend_momentum_same_sign": False,
    "require_di_matches_signal": False,
}


def deep_merge(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    out = dict(a)
    for k, v in b.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out
