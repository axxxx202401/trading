"""基于 PG trade_reviews 的复盘统计（按策略前缀与时间窗）。"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from web.models import TradeReview

_EPS = 1e-9


def _max_consecutive_losses(pnls: list[float]) -> int:
    cur = 0
    best = 0
    for p in pnls:
        if p < -_EPS:
            cur += 1
            if cur > best:
                best = cur
        else:
            cur = 0
    return best


def _aggregate_rows(rows: list[TradeReview]) -> dict[str, Any]:
    if not rows:
        return {
            "closes": 0,
            "wins": 0,
            "losses": 0,
            "breakeven": 0,
            "win_rate_pct": None,
            "total_pnl_usdt": 0.0,
            "avg_pnl_usdt": None,
            "max_consecutive_losses": 0,
            "loss_category_breakdown": [],
            "notes_top": [],
            "per_strategy": [],
        }

    wins = losses = be = 0
    total = 0.0
    pnls_ordered: list[float] = []
    cat_bucket: dict[str, dict[str, Any]] = defaultdict(lambda: {"count": 0, "total_pnl": 0.0})
    notes_counter: Counter[str] = Counter()
    strat_bucket: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"closes": 0, "wins": 0, "losses": 0, "pnl": 0.0}
    )

    for r in rows:
        pnl = float(r.pnl_usdt or 0.0)
        total += pnl
        pnls_ordered.append(pnl)
        st = (r.strategy or "").strip() or "?"
        sb = strat_bucket[st]
        sb["closes"] += 1
        sb["pnl"] += pnl

        if pnl > _EPS:
            wins += 1
            sb["wins"] += 1
        elif pnl < -_EPS:
            losses += 1
            sb["losses"] += 1
        else:
            be += 1

        cat = (r.loss_category or "unknown").strip() or "unknown"
        cat_bucket[cat]["count"] += 1
        cat_bucket[cat]["total_pnl"] += pnl

        note = (r.notes or "").strip() or "(空)"
        if len(note) > 200:
            note = note[:197] + "…"
        notes_counter[note] += 1

    decided = wins + losses
    wr = (100.0 * wins / decided) if decided else None
    n = len(rows)
    avg = (total / n) if n else None

    loss_cat_list = sorted(
        [
            {
                "category": k,
                "count": v["count"],
                "total_pnl": round(v["total_pnl"], 4),
            }
            for k, v in cat_bucket.items()
        ],
        key=lambda x: x["count"],
        reverse=True,
    )

    notes_top = [
        {"notes": k, "count": c}
        for k, c in notes_counter.most_common(12)
    ]

    per_strategy: list[dict[str, Any]] = []
    for name in sorted(strat_bucket.keys()):
        v = strat_bucket[name]
        d = v["wins"] + v["losses"]
        wr_s = (100.0 * v["wins"] / d) if d else None
        per_strategy.append(
            {
                "strategy": name,
                "closes": v["closes"],
                "wins": v["wins"],
                "losses": v["losses"],
                "win_rate_pct": round(wr_s, 2) if wr_s is not None else None,
                "total_pnl": round(v["pnl"], 4),
            }
        )
    per_strategy.sort(key=lambda x: abs(x["total_pnl"]), reverse=True)

    return {
        "closes": n,
        "wins": wins,
        "losses": losses,
        "breakeven": be,
        "win_rate_pct": round(wr, 2) if wr is not None else None,
        "total_pnl_usdt": round(total, 4),
        "avg_pnl_usdt": round(avg, 4) if avg is not None else None,
        "max_consecutive_losses": _max_consecutive_losses(pnls_ordered),
        "loss_category_breakdown": loss_cat_list,
        "notes_top": notes_top,
        "per_strategy": per_strategy,
    }


def trade_review_window_stats(
    session: Session,
    hours: int,
    strategy_prefix: str = "turbo",
    symbol: str | None = None,
) -> dict[str, Any]:
    """
    最近 ``hours`` 小时（UTC）内、策略名以 ``strategy_prefix`` 开头（如 turbo → 各 ``turbo:<合约>``）的复盘汇总。
    """
    hours = max(1, min(int(hours), 24 * 365))
    prefix = (strategy_prefix or "turbo").strip() or "turbo"
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)

    q = select(TradeReview).where(
        TradeReview.ts_utc >= cutoff,
        TradeReview.strategy.like(f"{prefix}%"),
    )
    if symbol and str(symbol).strip():
        q = q.where(TradeReview.symbol == str(symbol).strip().upper())

    q = q.order_by(TradeReview.ts_utc.asc())
    rows = list(session.execute(q).scalars().all())

    agg = _aggregate_rows(rows)
    hint = ""
    if not rows:
        hint = (
            "该窗口内无 trade_reviews 记录：平仓后会由引擎写入；若长期为空，请确认 PostgreSQL 与 journal 落库正常。"
        )

    return {
        "hours": hours,
        "strategy_prefix": prefix,
        "symbol_filter": str(symbol).strip().upper() if symbol and str(symbol).strip() else None,
        "cutoff_utc": cutoff.isoformat(),
        "as_of_utc": datetime.now(timezone.utc).isoformat(),
        "hint_if_empty": hint or None,
        **agg,
    }
