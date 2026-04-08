#!/usr/bin/env python3
"""
根据交易流水按策略汇总表现；默认从 PostgreSQL ``trade_journal_events`` 读取（需 DATABASE_URL），
可用 ``--csv`` 仅分析本地 CSV（迁移/离线）。

PnL 来自平仓时持仓的未实现盈亏快照（与交易所精确结算可能略有偏差），
用于对比 swing / scalp 相对强弱、换手与胜率，再结合
「币安 income 费后盈亏」做参数调整。

详见 docs/TRADE_JOURNAL_DB.md。

用法:
  python3 examples/analyze_journal.py
  python3 examples/analyze_journal.py --csv /path/to/trades_journal.csv
  python3 examples/analyze_journal.py --by-symbol
  python3 examples/analyze_journal.py --by-reason
"""
from __future__ import annotations

import argparse
import csv
import os
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_rows(path: str) -> list[dict[str, Any]]:
    if not os.path.isfile(path):
        return []
    rows: list[dict[str, Any]] = []
    with open(path, encoding="utf-8") as f:
        r = csv.DictReader(f)
        for row in r:
            rows.append(dict(row))
    return rows


def load_rows_from_database() -> list[dict[str, Any]]:
    from engine.trade_journal_pg import fetch_journal_rows_for_analytics

    return fetch_journal_rows_for_analytics(0)


def _parse_time_utc(raw: str) -> datetime | None:
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def filter_rows_recent_days(rows: list[dict[str, Any]], days: float) -> list[dict[str, Any]]:
    """保留 time_utc 在 [now- days, now] 内的行（UTC）。"""
    if days <= 0:
        return rows
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    out: list[dict[str, Any]] = []
    for row in rows:
        t = _parse_time_utc(row.get("time_utc") or "")
        if t is None or t >= cutoff:
            out.append(row)
    return out


def filter_rows_date_inclusive(
    rows: list[dict[str, Any]],
    start: date | None,
    end: date | None,
) -> list[dict[str, Any]]:
    """按 UTC 日期筛选 [start, end] 闭区间；None 表示不限制该端。"""
    if start is None and end is None:
        return rows
    out: list[dict[str, Any]] = []
    for row in rows:
        t = _parse_time_utc(row.get("time_utc") or "")
        if t is None:
            continue
        d = t.date()
        if start is not None and d < start:
            continue
        if end is not None and d > end:
            continue
        out.append(row)
    return out


def summarize(rows: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """
    返回 (overall_meta, per_strategy_stats)
    per_strategy: opens, close_events, total_pnl, wins, losses, breakeven
    """
    by_strat: defaultdict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "opens": 0,
            "close_events": 0,
            "total_pnl": 0.0,
            "wins": 0,
            "losses": 0,
            "breakeven": 0,
        }
    )

    for row in rows:
        strat = (row.get("strategy") or "").strip() or "(未标注)"
        ev = (row.get("event") or "").strip()

        if ev == "OPEN":
            by_strat[strat]["opens"] += 1
            continue

        if ev not in ("CLOSE_FULL", "CLOSE_PARTIAL"):
            continue

        raw = (row.get("pnl_usdt_est") or "").strip()
        if raw == "":
            continue
        try:
            pnl = float(raw)
        except ValueError:
            continue

        s = by_strat[strat]
        s["close_events"] += 1
        s["total_pnl"] += pnl
        if pnl > 1e-9:
            s["wins"] += 1
        elif pnl < -1e-9:
            s["losses"] += 1
        else:
            s["breakeven"] += 1

    meta = {
        "path": "",
        "total_rows": len(rows),
        "strategies": sorted(by_strat.keys()),
    }
    return meta, dict(by_strat)


def summarize_by_symbol(
    rows: list[dict[str, Any]], strategy_filter: str | None = None
) -> dict[tuple[str, str], dict[str, Any]]:
    """(strategy, symbol) -> stats"""
    key_stats: defaultdict[tuple[str, str], dict[str, Any]] = defaultdict(
        lambda: {
            "close_events": 0,
            "total_pnl": 0.0,
            "wins": 0,
            "losses": 0,
        }
    )

    for row in rows:
        strat = (row.get("strategy") or "").strip() or "(未标注)"
        if strategy_filter and strat != strategy_filter:
            continue
        ev = (row.get("event") or "").strip()
        if ev not in ("CLOSE_FULL", "CLOSE_PARTIAL"):
            continue
        raw = (row.get("pnl_usdt_est") or "").strip()
        if raw == "":
            continue
        try:
            pnl = float(raw)
        except ValueError:
            continue
        sym = (row.get("symbol") or "").strip() or "?"
        k = (strat, sym)
        st = key_stats[k]
        st["close_events"] += 1
        st["total_pnl"] += pnl
        if pnl > 1e-9:
            st["wins"] += 1
        elif pnl < -1e-9:
            st["losses"] += 1

    return dict(key_stats)


def bucket_close_reason(reason: str) -> str:
    """将 reason 粗分为几类，便于复盘止损/超时等占比。"""
    r = (reason or "").strip()
    if "止损" in r:
        return "止损触发"
    if "超时" in r:
        return "超时平仓"
    if "信号反转" in r:
        return "信号反转"
    if "保护" in r or ("止盈" in r and "失败" in r):
        return "保护/应急平仓"
    return "其他"


def summarize_by_reason(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """平仓原因桶 -> 笔数、合计 PnL、盈/亏笔数。"""
    buckets: defaultdict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "close_events": 0,
            "total_pnl": 0.0,
            "wins": 0,
            "losses": 0,
        }
    )
    for row in rows:
        ev = (row.get("event") or "").strip()
        if ev not in ("CLOSE_FULL", "CLOSE_PARTIAL"):
            continue
        raw = (row.get("pnl_usdt_est") or "").strip()
        if raw == "":
            continue
        try:
            pnl = float(raw)
        except ValueError:
            continue
        reason = row.get("reason") or ""
        b = bucket_close_reason(reason)
        st = buckets[b]
        st["close_events"] += 1
        st["total_pnl"] += pnl
        if pnl > 1e-9:
            st["wins"] += 1
        elif pnl < -1e-9:
            st["losses"] += 1
    return dict(buckets)


def _report_lines(
    source_label: str,
    rows: list[dict[str, Any]],
    by_symbol: bool,
    filter_note: str = "",
    by_reason: bool = False,
) -> list[str]:
    """生成与终端报表一致的文本行（便于追加到 md）。"""
    meta, by_strat = summarize(rows)
    meta["path"] = source_label
    lines: list[str] = []
    lines.append("=" * 72)
    lines.append("本地流水策略统计（平仓 PnL 为当时未实现盈亏估算，非精确结算）")
    if filter_note:
        lines.append(f"筛选: {filter_note}")
    lines.append(f"数据源: {source_label}")
    lines.append(f"行数: {meta['total_rows']}")
    lines.append("=" * 72)

    hdr = (
        f"{'策略':<14} {'开仓':>6} {'平仓笔数':>8} {'合计PnL(U)':>12} "
        f"{'胜率*':>8} {'盈':>5} {'亏':>5} {'平':>4}"
    )
    lines.append(hdr)
    lines.append("-" * len(hdr))

    for strat in sorted(by_strat.keys()):
        s = by_strat[strat]
        ce = s["close_events"]
        decided = s["wins"] + s["losses"]
        win_rate = (100.0 * s["wins"] / decided) if decided else 0.0
        wr_str = f"{win_rate:.1f}%" if decided else "—"
        lines.append(
            f"{strat:<14} {s['opens']:>6} {ce:>8} {s['total_pnl']:>12.4f} "
            f"{wr_str:>8} {s['wins']:>5} {s['losses']:>5} {s['breakeven']:>4}"
        )

    lines.append("-" * len(hdr))
    lines.append(
        "* 胜率 = 盈利平仓笔数 / (盈+亏)，不含打平；部分止盈会拆成多笔 CLOSE_PARTIAL。"
    )
    lines.append(
        "建议: 若某策略合计 PnL 长期为负但币安 income 费后更差，说明手续费/滑点侵蚀大，"
        "应提高阈值、降 scan、或拉长周期；若 swing 明显优于 scalp，可暂时降低 scalp 资金占比。"
    )

    if by_symbol:
        lines.append("")
        lines.append("=" * 72)
        lines.append("按 (策略, 交易对) 汇总（仅含平仓）")
        lines.append("=" * 72)
        sym_stats = summarize_by_symbol(rows)
        pair_lines = []
        for (st, sym), v in sorted(
            sym_stats.items(), key=lambda x: x[1]["total_pnl"]
        ):
            pair_lines.append((st, sym, v["close_events"], v["total_pnl"], v["wins"], v["losses"]))
        for st, sym, ce, tp, w, losses in sorted(pair_lines, key=lambda x: -abs(x[3]))[:24]:
            lines.append(
                f"  {st:<10} {sym:<12} 笔数={ce:>3}  PnL={tp:>10.4f}  盈{w} 亏{losses}"
            )
        if len(pair_lines) > 24:
            lines.append(f"  ... 另有 {len(pair_lines) - 24} 组，已省略")

    if by_reason:
        lines.append("")
        lines.append("=" * 72)
        lines.append("按平仓原因（reason 关键词归类，仅含平仓）")
        lines.append("=" * 72)
        by_r = summarize_by_reason(rows)
        for bucket in sorted(by_r.keys(), key=lambda k: by_r[k]["total_pnl"]):
            v = by_r[bucket]
            lines.append(
                f"  {bucket:<16} 笔数={v['close_events']:>3}  "
                f"合计PnL={v['total_pnl']:>10.4f}  盈{v['wins']} 亏{v['losses']}"
            )
        lines.append(
            "说明: 用于观察「止损/超时」是否主导亏损，再调杠杆、周期或排除品种。"
        )

    return lines


def _append_snapshot_md(
    log_path: str,
    source_label: str,
    rows: list[dict[str, Any]],
    filter_note: str,
) -> None:
    """追加一条 Markdown 快照（含 swing/scalp 表）。"""
    os.makedirs(os.path.dirname(log_path) or ".", exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lines = _report_lines(
        source_label, rows, by_symbol=False, filter_note=filter_note, by_reason=False
    )
    block = "\n".join(lines)
    header = f"\n\n## 快照 `{ts}`\n\n"
    meta = (
        f"- **数据源**: `{source_label}`\n"
        f"- **筛选**: {filter_note or '（全量）'}\n"
        f"- **行数**: {len(rows)}\n\n```text\n"
    )
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(header + meta)
        f.write(block)
        f.write("\n```\n")
    print(f"已追加: {os.path.abspath(log_path)}")


def _print_report(
    source_label: str,
    by_symbol: bool,
    rows: list[dict[str, Any]],
    filter_note: str = "",
    by_reason: bool = False,
) -> None:
    for line in _report_lines(
        source_label, rows, by_symbol, filter_note=filter_note, by_reason=by_reason
    ):
        print(line)


def _default_perf_log() -> str:
    return os.path.join(_ROOT, "data", "strategy_performance_log.md")


def main() -> None:
    ap = argparse.ArgumentParser(
        description="分析交易流水策略表现（默认 PostgreSQL，可选 CSV）",
    )
    ap.add_argument(
        "--csv",
        default="",
        help="可选：仅分析该 CSV；默认从 PostgreSQL trade_journal_events 读取",
    )
    ap.add_argument("--by-symbol", action="store_true", help="按交易对细分")
    ap.add_argument(
        "--by-reason",
        action="store_true",
        help="按平仓 reason 归类（止损/超时等），便于持续复盘",
    )
    ap.add_argument(
        "--recent-days",
        type=float,
        default=0,
        help="只统计最近 N 天内的流水（UTC，0=不过滤）",
    )
    ap.add_argument(
        "--date-from",
        default="",
        help="起始日期 UTC YYYY-MM-DD（含），与 --date-to 联用",
    )
    ap.add_argument(
        "--date-to",
        default="",
        help="结束日期 UTC YYYY-MM-DD（含）",
    )
    ap.add_argument(
        "--append-log",
        nargs="?",
        const="",
        default=None,
        metavar="PATH",
        help="将本次统计追加到 Markdown 日志（默认 data/strategy_performance_log.md）",
    )
    args = ap.parse_args()

    if args.csv.strip():
        source_label = os.path.abspath(args.csv.strip())
        rows = load_rows(source_label)
    else:
        source_label = "postgresql:trading_web.trade_journal_events"
        rows = load_rows_from_database()
    filter_note = ""

    if args.date_from or args.date_to:
        d0 = (
            date.fromisoformat(args.date_from)
            if args.date_from.strip()
            else None
        )
        d1 = date.fromisoformat(args.date_to) if args.date_to.strip() else None
        rows = filter_rows_date_inclusive(rows, d0, d1)
        filter_note = f"UTC 日期 [{args.date_from or '…'} ~ {args.date_to or '…'}]"
    elif args.recent_days and args.recent_days > 0:
        rows = filter_rows_recent_days(rows, args.recent_days)
        filter_note = f"最近 {args.recent_days:g} 天 (UTC)"

    if not rows:
        print(f"未找到或筛选后为空: {source_label}")
        print(
            "请确认 DATABASE_URL 与库内有流水，或使用 --csv；"
            "亦可调整 --recent-days / --date-from/--date-to。",
        )
        sys.exit(1)

    _print_report(
        source_label,
        args.by_symbol,
        rows,
        filter_note=filter_note,
        by_reason=args.by_reason,
    )

    if args.append_log is not None:
        log_path = args.append_log if args.append_log else _default_perf_log()
        _append_snapshot_md(log_path, source_label, rows, filter_note)


if __name__ == "__main__":
    main()
