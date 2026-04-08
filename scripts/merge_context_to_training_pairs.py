#!/usr/bin/env python3
"""
将「行情+策略快照」NDJSON（market_strategy_context）与「平仓流水」对齐，生成 mlx-lm chat 格式 JSONL，
可并入 data/lora/train_auto_append.jsonl → merge_auto_lora_samples.sh → LoRA 训练（自我迭代数据闭环）。

对齐规则：对每笔平仓，在 ±window 秒内找时间最近的一条快照（默认不过滤品种；快照为全市场摘要）。

用法:
  python3 scripts/merge_context_to_training_pairs.py --dry-run
  python3 scripts/merge_context_to_training_pairs.py \\
    --context data/lora/market_strategy_context.jsonl \\
    --closes data/lora/pg_closes_export.ndjson \\
    --out data/lora/merged_context_supervised.jsonl

从 PG 直接读平仓（需 DATABASE_URL）:
  python3 scripts/merge_context_to_training_pairs.py --from-pg --days 60 --out data/lora/merged.jsonl

审阅后追加到学习队列（慎用）:
  CONFIRM_APPEND=1 python3 scripts/merge_context_to_training_pairs.py ... --append-to-auto
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def _parse_utc(s: str) -> datetime:
    s = (s or "").strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    return datetime.fromisoformat(s).astimezone(timezone.utc)


def _load_context_lines(path: Path) -> list[tuple[datetime, dict[str, Any]]]:
    out: list[tuple[datetime, dict[str, Any]]] = []
    if not path.is_file():
        return out
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            raw = d.get("as_of_utc") or d.get("as_of")
            if not raw:
                continue
            try:
                ts = _parse_utc(str(raw))
            except (ValueError, TypeError):
                continue
            out.append((ts, d))
    out.sort(key=lambda x: x[0])
    return out


def _nearest_context(
    t: datetime,
    contexts: list[tuple[datetime, dict[str, Any]]],
    window_sec: float,
) -> tuple[dict[str, Any] | None, float | None]:
    """返回 (record, |delta|秒) 或 (None, None)。"""
    if not contexts:
        return None, None
    best: dict[str, Any] | None = None
    best_delta: float | None = None
    for ts, rec in contexts:
        delta = abs((t - ts).total_seconds())
        if delta > window_sec:
            continue
        if best_delta is None or delta < best_delta:
            best_delta = delta
            best = rec
    return best, best_delta


def _load_closes_from_file(path: Path) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except json.JSONDecodeError:
                continue
            if d.get("kind") != "trade_journal_close" and "time_utc" not in d:
                continue
            out.append(d)
    return out


def _load_closes_from_pg(days: int) -> list[dict[str, Any]]:
    from sqlalchemy import select

    from web.database import SessionLocal
    from web.models import TradeJournalEvent

    cutoff = datetime.now(timezone.utc) - timedelta(days=max(1, min(days, 3650)))
    sess = SessionLocal()
    try:
        rows = list(
            sess.execute(
                select(TradeJournalEvent)
                .where(
                    TradeJournalEvent.time_utc >= cutoff,
                    TradeJournalEvent.event.in_(["CLOSE_FULL", "CLOSE_PARTIAL"]),
                )
                .order_by(TradeJournalEvent.time_utc.asc())
            ).scalars().all()
        )
    finally:
        sess.close()
    out: list[dict[str, Any]] = []
    for r in rows:
        out.append(
            {
                "schema_version": 1,
                "kind": "trade_journal_close",
                "time_utc": r.time_utc.isoformat(),
                "strategy": r.strategy,
                "symbol": r.symbol,
                "side": r.side,
                "event": r.event,
                "qty": r.qty,
                "pnl_usdt_est": r.pnl_usdt_est,
                "reason": (r.reason or "")[:2000],
            }
        )
    return out


def _build_messages(
    close: dict[str, Any],
    ctx: dict[str, Any] | None,
    delta_sec: float | None,
) -> dict[str, Any]:
    from llm.prompts import SYSTEM_CONTEXT_TRADE_PAIR

    user_obj: dict[str, Any] = {
        "task": "context_close_supervision",
        "close": {
            "time_utc": close.get("time_utc"),
            "strategy": close.get("strategy"),
            "symbol": close.get("symbol"),
            "side": close.get("side"),
            "event": close.get("event"),
            "pnl_usdt_est": close.get("pnl_usdt_est"),
            "reason": (close.get("reason") or "")[:1500],
        },
        "nearest_market_context": ctx,
        "match_delta_sec": delta_sec,
    }
    user_text = json.dumps(user_obj, ensure_ascii=False, separators=(",", ":"))

    reason = (close.get("reason") or "")[:200]
    pnl = close.get("pnl_usdt_est")
    sym = close.get("symbol")
    strat = close.get("strategy")
    summary = f"{sym} {strat} 平仓，估算盈亏 {pnl} USDT；原因摘要：{reason[:100]}"
    if ctx and ctx.get("as_of_utc"):
        summary += f"；对应快照 UTC {ctx.get('as_of_utc')}"
    assistant_obj = {
        "summary_zh": summary,
        "pattern_tags": ["merged_context_close", "auto_template"],
        "risk_note": "样本由历史平仓与最近行情快照对齐生成，仅供归纳学习，不保证未来表现，不构成投资建议。",
    }
    assistant_text = json.dumps(assistant_obj, ensure_ascii=False, separators=(",", ":"))

    return {
        "messages": [
            {"role": "system", "content": SYSTEM_CONTEXT_TRADE_PAIR},
            {"role": "user", "content": user_text},
            {"role": "assistant", "content": assistant_text},
        ]
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="快照 NDJSON + 平仓 → chat 格式 JSONL（LoRA）")
    ap.add_argument(
        "--context",
        default=str(_ROOT / "data" / "lora" / "market_strategy_context.jsonl"),
        help="market_strategy_context 路径",
    )
    ap.add_argument(
        "--closes",
        default="",
        help="prepare_llm_dataset_from_pg 导出的 NDJSON；与 --from-pg 二选一",
    )
    ap.add_argument("--from-pg", action="store_true", help="从 PostgreSQL 读平仓（需 DATABASE_URL）")
    ap.add_argument("--days", type=int, default=90, help="--from-pg 时回溯天数")
    ap.add_argument("--window-sec", type=float, default=7200.0, help="对齐时间窗（秒）")
    ap.add_argument(
        "--out",
        default="",
        help="输出 chat JSONL；默认 data/lora/merged_context_supervised.jsonl",
    )
    ap.add_argument("--dry-run", action="store_true", help="只打印统计与首条预览，不写文件")
    ap.add_argument(
        "--append-to-auto",
        action="store_true",
        help="写入 --out 后追加到 train_auto_append.jsonl（需环境变量 CONFIRM_APPEND=1）",
    )
    args = ap.parse_args()

    ctx_path = Path(args.context)
    contexts = _load_context_lines(ctx_path)
    if args.from_pg:
        closes = _load_closes_from_pg(args.days)
    elif args.closes.strip():
        closes = _load_closes_from_file(Path(args.closes.strip()))
    else:
        print("请指定 --closes 文件或 --from-pg", file=sys.stderr)
        return 2

    out_path = Path(
        args.out.strip()
        or str(_ROOT / "data" / "lora" / "merged_context_supervised.jsonl")
    )

    lines_out: list[str] = []
    matched = 0
    unmatched = 0
    for c in closes:
        try:
            t = _parse_utc(str(c.get("time_utc", "")))
        except (ValueError, TypeError):
            continue
        ctx, delta = _nearest_context(t, contexts, args.window_sec)
        if ctx is None:
            unmatched += 1
            continue
        matched += 1
        msg = _build_messages(c, ctx, delta)
        lines_out.append(json.dumps(msg, ensure_ascii=False))

    print(
        f"快照条数={len(contexts)} 平仓条数={len(closes)} "
        f"窗内对齐={matched} 无快照={unmatched} 输出={len(lines_out)}",
        file=sys.stderr,
    )

    if args.dry_run:
        if lines_out:
            print("--- 首条预览 ---")
            print(lines_out[0][:2000])
        return 0

    os.makedirs(out_path.parent, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        for line in lines_out:
            f.write(line + "\n")
    print(f"已写入 {len(lines_out)} 行 → {out_path}", file=sys.stderr)

    if args.append_to_auto:
        if os.environ.get("CONFIRM_APPEND", "").strip() != "1":
            print("未追加：请设置 CONFIRM_APPEND=1 确认写入 train_auto_append.jsonl", file=sys.stderr)
            return 1
        auto_p = _ROOT / "data" / "lora" / "train_auto_append.jsonl"
        with open(out_path, encoding="utf-8") as src, open(auto_p, "a", encoding="utf-8") as dst:
            dst.write(src.read())
        print(f"已追加到 {auto_p}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
