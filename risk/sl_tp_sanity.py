"""
止盈止损合理性校验 — 检测不合理的 SL/TP 并给出修正建议。

在每次扫描循环中由 StrategyInstance 调用，确保已持仓位的保护单始终合理。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

logger = logging.getLogger(__name__)

# 校验阈值
MAX_SL_PCT = 0.05          # SL 距离 > 入场价 5% → 风险过大
MAX_TP_PCT = 0.10          # TP 距离 > 入场价 10% → 不切实际
MIN_SL_ATR_MULT = 0.3      # SL 距离 < 0.3×ATR → 噪音易扫损
MAX_SL_ATR_MULT = 4.0      # SL 距离 > 4.0×ATR → 参数可能过时
MAX_RR_RATIO = 4.5          # 盈亏比 > 4.5:1 → 止盈过远
MIN_RR_RATIO = 0.3          # 盈亏比 < 0.3:1 → 止盈过近
MAX_TP_ATR_MULT = 8.0       # TP 距离 > 8×ATR → 不合理


@dataclass
class SanityIssue:
    """一条不合理问题。"""
    code: str
    severity: str       # "warn" | "critical"
    description: str


def validate_sl_tp(
    direction: str,
    entry_price: float,
    sl_price: float,
    tp_price: float,
    atr_value: float,
    *,
    max_sl_pct: float = MAX_SL_PCT,
    max_tp_pct: float = MAX_TP_PCT,
    min_sl_atr: float = MIN_SL_ATR_MULT,
    max_sl_atr: float = MAX_SL_ATR_MULT,
    max_rr: float = MAX_RR_RATIO,
    min_rr: float = MIN_RR_RATIO,
    max_tp_atr: float = MAX_TP_ATR_MULT,
) -> list[SanityIssue]:
    """
    校验 SL/TP 合理性，返回问题列表（空 = 全部合理）。

    Args:
        direction: "LONG" / "SHORT"
        entry_price: 入场价
        sl_price: 止损价
        tp_price: 止盈价（首档或单档）
        atr_value: 当前 ATR(14) 值
    """
    issues: list[SanityIssue] = []
    if entry_price <= 0 or atr_value <= 0:
        return issues

    is_long = direction.upper() == "LONG"

    sl_dist = abs(entry_price - sl_price)
    tp_dist = abs(tp_price - entry_price)
    sl_pct = sl_dist / entry_price
    tp_pct = tp_dist / entry_price
    sl_atr = sl_dist / atr_value if atr_value > 0 else 0
    tp_atr = tp_dist / atr_value if atr_value > 0 else 0
    rr = tp_dist / sl_dist if sl_dist > 1e-10 else 999

    # 1. 方向一致性
    if is_long:
        if sl_price >= entry_price:
            issues.append(SanityIssue("SL_WRONG_SIDE", "critical", f"LONG SL={sl_price:.2f} >= entry={entry_price:.2f}"))
        if tp_price <= entry_price:
            issues.append(SanityIssue("TP_WRONG_SIDE", "critical", f"LONG TP={tp_price:.2f} <= entry={entry_price:.2f}"))
    else:
        if sl_price <= entry_price:
            issues.append(SanityIssue("SL_WRONG_SIDE", "critical", f"SHORT SL={sl_price:.2f} <= entry={entry_price:.2f}"))
        if tp_price >= entry_price:
            issues.append(SanityIssue("TP_WRONG_SIDE", "critical", f"SHORT TP={tp_price:.2f} >= entry={entry_price:.2f}"))

    # 2. SL 太近（排除「已移至保本附近」的极小距离，避免与主动管理移 SL 冲突、反复触发自动修正）
    be_zone = entry_price * 0.0012
    near_breakeven = sl_dist <= be_zone and sl_dist > 0
    if not near_breakeven and sl_atr < min_sl_atr and sl_dist > 0:
        issues.append(SanityIssue(
            "SL_TOO_CLOSE", "critical",
            f"SL 距离 {sl_dist:.2f} ({sl_atr:.2f}×ATR) < {min_sl_atr}×ATR，噪音易扫损",
        ))

    # 3. SL 太远
    if sl_pct > max_sl_pct:
        issues.append(SanityIssue(
            "SL_TOO_FAR", "warn",
            f"SL 距离 {sl_pct:.1%} > {max_sl_pct:.0%} 入场价，单笔风险过大",
        ))
    if sl_atr > max_sl_atr:
        issues.append(SanityIssue(
            "SL_ATR_TOO_WIDE", "warn",
            f"SL 距离 {sl_atr:.1f}×ATR > {max_sl_atr}×ATR，参数可能过时",
        ))

    # 4. TP 太远
    if tp_pct > max_tp_pct:
        issues.append(SanityIssue(
            "TP_TOO_FAR", "warn",
            f"TP 距离 {tp_pct:.1%} > {max_tp_pct:.0%} 入场价，几乎不可达",
        ))
    if tp_atr > max_tp_atr:
        issues.append(SanityIssue(
            "TP_ATR_TOO_FAR", "warn",
            f"TP 距离 {tp_atr:.1f}×ATR > {max_tp_atr}×ATR",
        ))

    # 5. 盈亏比极端
    if rr > max_rr:
        issues.append(SanityIssue(
            "RR_TOO_HIGH", "warn",
            f"盈亏比 1:{rr:.1f} > 1:{max_rr:.0f}，TP 过远/SL 过近",
        ))
    if rr < min_rr:
        issues.append(SanityIssue(
            "RR_TOO_LOW", "warn",
            f"盈亏比 1:{rr:.2f} < 1:{min_rr:.1f}，TP 过近/SL 过远",
        ))

    return issues


def has_critical_issues(issues: list[SanityIssue]) -> bool:
    return any(i.severity == "critical" for i in issues)


def format_issues(issues: list[SanityIssue]) -> str:
    return "; ".join(f"[{i.code}] {i.description}" for i in issues)


def should_skip_sl_tp_rehang(
    entry_price: float,
    old_sl: float,
    new_sl: float,
    old_tp: float,
    new_tp: float,
    atr_value: float,
    *,
    entry_frac: float | None = None,
    atr_mult: float | None = None,
    abs_floor: float | None = None,
) -> bool:
    """
    自动修正后的 SL/TP 与当前几乎一致时，不必撤单重挂（减少无意义 API 与 Telegram）。

    阈值 ``thr = max(入场×entry_frac, ATR×atr_mult, abs_floor)``；未传参时使用模块默认，
    与 ``TradingProfile.sl_tp_rehang_skip_*`` 默认值一致。
    """
    if entry_price <= 0:
        return False
    use_defaults = entry_frac is None and atr_mult is None and abs_floor is None
    ef = float(entry_frac) if entry_frac is not None else 1.2e-4
    am = float(atr_mult) if atr_mult is not None else 0.05
    af = float(abs_floor) if abs_floor is not None else 0.32
    d_sl = abs(float(new_sl) - float(old_sl))
    d_tp = abs(float(new_tp) - float(old_tp))
    thr = max(entry_price * ef, float(atr_value) * am, af)
    if use_defaults:
        thr = max(thr, entry_price * 2.5e-4, float(atr_value) * 0.12)
    return d_sl <= thr and d_tp <= thr
