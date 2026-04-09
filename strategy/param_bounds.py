"""
核心交易参数按策略类型（swing / scalp / turbo）的静态上下限夹紧。

**适用范围**：三种模板策略 **全部** 在 ``_BOUNDS`` 中有独立区间；任意加载路径
（DB 绑定、YAML、自适应写库）最终合并进 ``TradingProfile`` 或 ``extra_params`` 时
都会经过夹紧（见 ``profile._merge_block_into_profile``、``db_adaptive``、
``market_regime_adaptive``）。

目的：
- 防止 db_adaptive / market_regime / 手工 extra_params 长期把锚点推到与策略初衷相反的区域
  （例如 turbo entry 顶到 2.35+，变成事实上的低频策略）。
- 加载 TradingProfile 时与写回 PostgreSQL 时共用同一套边界，行为一致。

「傻瓜交易」常见成因（与本模块互补，而非单靠夹紧解决）：
- db_adaptive 按 symbol 混算多策略流水、且 total_pnl<0 即加压；
- 止损过窄 + 手续费导致微利无法覆盖；
- 多档自适应与动态 SL 在锚点漂移后叠加。

边界为保守默认，可按项目需要在下方字典中微调。
"""
from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)

VALID_KINDS = frozenset({"swing", "scalp", "turbo"})

# 每种策略：字段 -> (min, max)；未列出的字段不夹紧
_BOUNDS: dict[str, dict[str, tuple[float, float]]] = {
    "turbo": {
        "entry_threshold": (1.0, 2.05),
        "strong_threshold": (2.0, 3.45),
        "stop_loss_atr_mult": (1.35, 2.55),
        "tp_ratio": (1.05, 1.95),
        "min_tp1_profit_fee_mult": (2.85, 4.5),
        "fee_assume_round_trip_pct": (0.0008, 0.0016),
    },
    "scalp": {
        "entry_threshold": (1.55, 2.65),
        "strong_threshold": (2.45, 4.05),
        "stop_loss_atr_mult": (1.75, 3.05),
        "tp_ratio": (2.2, 4.8),
        "min_tp1_profit_fee_mult": (3.0, 5.5),
        "fee_assume_round_trip_pct": (0.001, 0.0018),
    },
    "swing": {
        "entry_threshold": (2.0, 3.35),
        "strong_threshold": (3.25, 5.2),
        "stop_loss_atr_mult": (2.05, 3.25),
        "tp_ratio": (1.45, 4.5),
        "min_tp1_profit_fee_mult": (3.5, 6.5),
        "fee_assume_round_trip_pct": (0.0008, 0.0014),
    },
}

_MIN_STRONG_OVER_ENTRY = 0.18


def min_tp1_profit_fee_mult_bounds(strategy_style: str) -> tuple[float, float]:
    """
    ``min_tp1_profit_fee_mult`` 在 swing / scalp / turbo 下的静态 [lo, hi]，
    与 ``_BOUNDS`` 一致；动态解析首止盈手续费倍数时与此对齐。
    """
    kind = str(strategy_style or "").strip().lower()
    if kind not in VALID_KINDS:
        kind = "swing"
    bounds = _BOUNDS.get(kind, _BOUNDS["swing"])
    return bounds.get("min_tp1_profit_fee_mult", (3.5, 6.5))


def resolve_strategy_kind(
    base_kind: str,
    params: dict[str, Any] | None = None,
) -> str:
    """
    解析应使用哪套上下限（swing / scalp / turbo 必居其一）：

    1. ``params["strategy_style"]`` 合法则优先（与 ``TradingProfile.strategy_style`` 对齐）；
    2. 否则 ``base_kind``（模板 ``StrategyTemplate.base_kind`` 或 ``profile.name``）；
    3. 仍非法则回退 ``swing``。
    """
    if params:
        ss = str(params.get("strategy_style") or "").strip().lower()
        if ss in VALID_KINDS:
            return ss
    k = str(base_kind or "").strip().lower()
    if k in VALID_KINDS:
        return k
    return "swing"


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def clamp_flat_params(
    params: dict[str, Any],
    base_kind: str,
) -> tuple[dict[str, Any], list[str]]:
    """
    对扁平参数字典中的核心数值做夹紧；返回 (新字典, 人类可读说明列表)。
    ``base_kind`` 为模板种类；若与 ``params`` 中 ``strategy_style`` 需对齐，
    传入完整 ``params`` 供 :func:`resolve_strategy_kind` 解析。
    """
    kind = resolve_strategy_kind(base_kind, params)
    bounds = _BOUNDS.get(kind, _BOUNDS["swing"])
    out = dict(params)
    notes: list[str] = []

    for key, (lo, hi) in bounds.items():
        if key not in out:
            continue
        try:
            raw = float(out[key])
        except (TypeError, ValueError):
            continue
        c = _clamp(raw, lo, hi)
        if abs(c - raw) > 1e-9:
            notes.append(f"{key} {raw:.4f}→{c:.4f} [{lo},{hi}]")
            out[key] = c

    # strong 至少略高于 entry（避免配置错误）
    try:
        e = float(out.get("entry_threshold", 0))
        s = float(out.get("strong_threshold", 0))
        if e > 0 and s > 0 and s < e + _MIN_STRONG_OVER_ENTRY:
            s2 = round(e + _MIN_STRONG_OVER_ENTRY, 4)
            hi = bounds.get("strong_threshold", (s2, s2))[1]
            s2 = min(s2, hi)
            if abs(s2 - s) > 1e-9:
                notes.append(f"strong_threshold {s:.4f}→{s2:.4f} (≥entry+{_MIN_STRONG_OVER_ENTRY})")
                out["strong_threshold"] = s2
    except (TypeError, ValueError):
        pass

    return out, notes


def apply_core_param_bounds(profile: Any) -> list[str]:
    """
    就地夹紧 ``TradingProfile`` 上可覆盖的核心字段；返回说明列表（便于打日志）。
    对 **swing / scalp / turbo** 均执行；种类优先 ``strategy_style``，否则 ``name`` / 回退。
    """
    block: dict[str, Any] = {}
    for key in (
        "entry_threshold",
        "strong_threshold",
        "stop_loss_atr_mult",
        "tp_ratio",
        "min_tp1_profit_fee_mult",
        "fee_assume_round_trip_pct",
    ):
        if hasattr(profile, key):
            v = getattr(profile, key)
            if v is not None:
                try:
                    block[key] = float(v)
                except (TypeError, ValueError):
                    pass

    hint: dict[str, Any] = {**block, "strategy_style": getattr(profile, "strategy_style", None)}
    new_d, notes = clamp_flat_params(hint, getattr(profile, "name", "swing"))
    for key, val in new_d.items():
        if key in block and hasattr(profile, key):
            setattr(profile, key, type(getattr(profile, key))(val))

    if notes:
        logger.info(
            "[%s] 核心参数已夹紧: %s",
            getattr(profile, "strategy_key", resolve_strategy_kind("swing", hint)),
            "; ".join(notes),
        )
    return notes
