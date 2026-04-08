"""
走步 / 信号扫描统一报告（JSON + 可选 Markdown）。

基于 ``examples/signal_scan.run_scan``：历史 K 线 + ``MultiFactorScorer`` 分布统计。
**非**撮合资金曲线；样本外窗口为「最近 N 天」独立拉 K 对比，非严格时序切分。

见 docs/PROJECT_IMPROVEMENT_PLAN.md P1-1。
"""
from __future__ import annotations

import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent


def _load_run_scan():
    """examples 非包，动态加载 signal_scan.run_scan。"""
    p = _ROOT / "examples" / "signal_scan.py"
    spec = importlib.util.spec_from_file_location("signal_scan_mod", p)
    if spec is None or spec.loader is None:
        raise ImportError(f"无法加载 {p}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.run_scan


def build_report_dict(
    in_sample: dict[str, Any],
    out_sample: dict[str, Any] | None = None,
    *,
    oos_note: str | None = None,
) -> dict[str, Any]:
    """包装为可序列化实验报告（不含行情拉取）。"""
    rep: dict[str, Any] = {
        "schema_version": 1,
        "kind": "signal_scan_walk",
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "in_sample": in_sample,
        "notes": {
            "disclaimer": (
                "非撮合回测，仅为 MultiFactorScorer 信号分布与粗窗口对比；"
                "不构成收益承诺，与实盘费后盈亏可能差异很大。"
            ),
        },
    }
    if out_sample is not None:
        rep["out_of_sample"] = out_sample
    if oos_note:
        rep["notes"]["out_of_sample"] = oos_note
    return rep


def report_to_markdown(report: dict[str, Any]) -> str:
    """人类可读摘要，便于贴入 experiments/ 或 PR。"""
    lines: list[str] = [
        "# 走步报告（signal_scan）",
        "",
        f"- 生成 UTC：`{report.get('generated_at_utc', '')}`",
        "",
        "## 样本内（全窗口）",
        "",
    ]
    ins = report.get("in_sample") or {}
    for k, v in sorted(ins.items()):
        if k == "distribution":
            continue
        lines.append(f"- **{k}**：`{v}`")
    notes_ins = (
        "atr14_ratio_percentile_rank / atr14_last_over_close_pct：窗口内 ATR/close 经验分位；"
        "buy_hold_return_from_first_scored_bar_pct：自首次打分 K 起买入持有基准（非策略收益）。"
    )
    if ins.get("atr14_ratio_percentile_rank") is not None or ins.get(
        "buy_hold_return_from_first_scored_bar_pct"
    ) is not None:
        lines.extend(["", f"> {notes_ins}", ""])
    dist = ins.get("distribution") or {}
    lines.append("")
    lines.append("### 信号分布")
    for name, n in sorted(dist.items(), key=lambda x: -x[1]):
        lines.append(f"- {name}: {n}")
    oos = report.get("out_of_sample")
    if oos:
        lines.extend(["", "## 样本外（最近子窗口）", ""])
        for k, v in sorted(oos.items()):
            if k == "distribution":
                continue
            lines.append(f"- **{k}**：`{v}`")
        d2 = oos.get("distribution") or {}
        lines.append("")
        lines.append("### 信号分布")
        for name, n in sorted(d2.items(), key=lambda x: -x[1]):
            lines.append(f"- {name}: {n}")
    notes = report.get("notes") or {}
    if notes.get("out_of_sample"):
        lines.extend(["", f"> {notes['out_of_sample']}", ""])
    lines.append(f"> {notes.get('disclaimer', '')}")
    return "\n".join(lines)


def run_walk_report(
    *,
    symbol: str,
    interval: str,
    days: int,
    entry_threshold: float,
    strong_threshold: float,
    min_bars: int,
    oos_days: int | None,
    csv_path: str | None,
) -> dict[str, Any]:
    """拉 K 线并生成报告（需网络与 binance/config.yaml）。"""
    run_scan = _load_run_scan()

    in_sample = run_scan(
        symbol=symbol,
        interval=interval,
        days=days,
        entry_threshold=entry_threshold,
        strong_threshold=strong_threshold,
        min_bars=min_bars,
        csv_path=csv_path,
    )
    out_sample = None
    oos_note = None
    if oos_days is not None and oos_days > 0 and oos_days < days:
        out_sample = run_scan(
            symbol=symbol,
            interval=interval,
            days=oos_days,
            entry_threshold=entry_threshold,
            strong_threshold=strong_threshold,
            min_bars=min(20, min_bars),
            csv_path=None,
        )
        oos_note = f"最近 {oos_days} 天独立拉取；与全窗口 {days} 天对比，非严格 walk-forward 切分。"
    return build_report_dict(in_sample, out_sample, oos_note=oos_note)


def dumps_json(report: dict[str, Any]) -> str:
    return json.dumps(report, ensure_ascii=False, indent=2)
