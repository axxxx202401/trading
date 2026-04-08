"""
根据多周期 K 线摘要生成「user + assistant」文本，用于 LoRA 训练（规则合成标签，非实盘信号）。
assistant 为单行 JSON，与 llm/prompts.py SYSTEM_TRADING_ASSISTANT 约定一致。
"""
from __future__ import annotations

import json
from typing import Any


def _pct_change(a: float, b: float) -> float:
    if b == 0:
        return 0.0
    return (a - b) / b * 100.0


def summarize_kline_rows(rows: list[list] | None, label: str) -> dict[str, Any]:
    """Binance kline 行列表 → 简要统计。"""
    if not rows:
        return {"interval": label, "bars": 0, "error": "no_data"}
    h = [float(x[2]) for x in rows]
    low = [float(x[3]) for x in rows]
    c = [float(x[4]) for x in rows]
    v = [float(x[5]) for x in rows]
    last = c[-1]
    first = c[0]
    hi = max(h)
    lo = min(low)
    return {
        "interval": label,
        "bars": len(rows),
        "open_first": round(first, 8),
        "close_last": round(last, 8),
        "high_window": round(hi, 8),
        "low_window": round(lo, 8),
        "range_pct": round(_pct_change(hi, lo), 4) if lo else 0.0,
        "window_return_pct": round(_pct_change(last, first), 4),
        "volume_sum": round(sum(v), 4),
    }


def build_user_message(
    symbol: str,
    as_of_iso: str,
    snapshots: dict[str, dict[str, Any]],
    *,
    task: str = "historical_market_snapshot",
) -> str:
    payload = {
        "task": task,
        "as_of": as_of_iso,
        "symbol": symbol,
        "intervals": snapshots,
        "note": "以下为历史时刻多周期行情摘要，用于训练；非实时指令。",
    }
    return json.dumps(payload, ensure_ascii=False)


def synthetic_assistant_json(
    symbol: str,
    snapshots: dict[str, dict[str, Any]],
) -> str:
    """
    基于简单规则生成与引擎类似的 JSON 标签（弱监督）。
    使用 1h/4h 窗口回报估计「伪信号」，仅用于训练格式对齐。
    """
    h1 = snapshots.get("1h") or {}
    h4 = snapshots.get("4h") or {}
    d1 = snapshots.get("1d") or {}
    ret_h = float(h1.get("window_return_pct") or 0)
    ret_4h = float(h4.get("window_return_pct") or 0)
    ret_d = float(d1.get("window_return_pct") or 0)

    # 合成 score ∈ [-8, 8] 量级，与 MultiFactorScorer 输出量级大致可比
    score = max(-8.0, min(8.0, ret_h * 0.35 + ret_4h * 0.2 + ret_d * 0.1))

    if score >= 5.5:
        sig = "STRONG_LONG"
    elif score >= 3.0:
        sig = "LONG"
    elif score <= -5.5:
        sig = "STRONG_SHORT"
    elif score <= -3.0:
        sig = "SHORT"
    else:
        sig = "WAIT"

    cautions: list[str] = []
    rng = float(h1.get("range_pct") or 0)
    if rng > 5:
        cautions.append("短周期波动区间较大，注意滑点与杠杆。")
    if abs(ret_d) > 8:
        cautions.append("日线波动剧烈，不宜重仓。")
    if sig == "WAIT":
        cautions.append("多周期动能不一致或处于震荡，规则引擎倾向观望。")

    summary = (
        f"{symbol} 在 as_of 附近：1h 窗口涨跌约 {ret_h:.2f}%，"
        f"4h 约 {ret_4h:.2f}%，日线窗口约 {ret_d:.2f}%。"
        f"合成参考信号为 {sig}（score≈{score:.2f}），仅供训练对齐格式。"
    )

    out = {
        "echo": {"symbol": symbol, "engine_signal": sig, "score": round(score, 2)},
        "agreement": True,
        "summary_zh": summary,
        "cautions": cautions,
    }
    return json.dumps(out, ensure_ascii=False)
