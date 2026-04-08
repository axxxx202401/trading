"""
按策略聚合平仓流水，写入 strategy_metric_snapshots，供仪表盘追溯与学习曲线。

由 MultiStrategyBot 周期性调用（默认 1h）；也可在 Web 进程内手动触发（未来扩展）。
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from web.models import StrategyMetricSnapshot, TradeJournalEvent


def _parse_pnl(s: str | None) -> float:
    if not s or not str(s).strip():
        return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def aggregate_strategy_closes(
    session: Session,
    strategy_name: str,
    period_start: datetime,
    period_end: datetime,
) -> dict[str, Any]:
    """单策略在时间窗内的平仓统计。"""
    rows = list(
        session.execute(
            select(TradeJournalEvent).where(
                TradeJournalEvent.strategy == strategy_name,
                TradeJournalEvent.time_utc >= period_start,
                TradeJournalEvent.time_utc <= period_end,
                TradeJournalEvent.event.in_(["CLOSE_FULL", "CLOSE_PARTIAL"]),
            )
        )
        .scalars()
        .all()
    )
    wins = losses = 0
    pnl_sum = 0.0
    for r in rows:
        p = _parse_pnl(r.pnl_usdt_est)
        pnl_sum += p
        if p > 1e-9:
            wins += 1
        elif p < -1e-9:
            losses += 1
    decided = wins + losses
    wr = (100.0 * wins / decided) if decided else None
    return {
        "close_count": len(rows),
        "win_count": wins,
        "loss_count": losses,
        "win_rate_pct": round(wr, 4) if wr is not None else None,
        "total_pnl_usdt": round(pnl_sum, 8),
    }


def record_periodic_snapshots(
    session: Session,
    *,
    trading_root: str,
    testnet: bool,
    strategy_names: list[str],
) -> int:
    """
    为每个策略写入 24h / 7d 两个窗口的快照行；返回插入行数。
    主网亦写入（便于审计）；若环境变量 STRATEGY_METRICS_SNAPSHOT_MAINNET=0 且非测试网则跳过。
    """
    if not testnet:
        if os.environ.get("STRATEGY_METRICS_SNAPSHOT_MAINNET", "1").strip() in (
            "0",
            "false",
            "False",
        ):
            return 0

    now = datetime.now(timezone.utc)
    names = [n.strip() for n in strategy_names if n and str(n).strip()]
    if not names:
        return 0

    from pathlib import Path

    from strategy.strategy_growth import (
        get_deltas_for_strategies,
        get_symbol_deltas_for_strategies,
        load_growth_config,
    )

    yaml_path = str(Path(trading_root) / "binance" / "config.yaml")
    try:
        from web.services.runtime_settings_service import get_effective_strategy_growth

        growth_cfg = get_effective_strategy_growth(session, yaml_path)
    except Exception:
        growth_cfg = load_growth_config(yaml_path)
    try:
        state_path = growth_cfg.state_path
        if not os.path.isabs(state_path):
            state_path = str(Path(trading_root) / state_path)
        strat_deltas = get_deltas_for_strategies(state_path, names)
        sym_deltas = get_symbol_deltas_for_strategies(state_path, names)
    except Exception:
        strat_deltas = {n: 0.0 for n in names}
        sym_deltas = {n: {} for n in names}

    windows = (
        ("24h", now - timedelta(hours=24)),
        ("7d", now - timedelta(days=7)),
    )

    n_insert = 0
    for sname in names:
        gd = float(strat_deltas.get(sname, 0.0) or 0.0)
        sd = sym_deltas.get(sname) or {}
        for label, start in windows:
            agg = aggregate_strategy_closes(session, sname, start, now)
            row = StrategyMetricSnapshot(
                snapshot_at_utc=now,
                testnet=testnet,
                strategy_name=sname,
                window_label=label,
                period_start_utc=start,
                period_end_utc=now,
                close_count=int(agg["close_count"]),
                win_count=int(agg["win_count"]),
                loss_count=int(agg["loss_count"]),
                win_rate_pct=agg["win_rate_pct"],
                total_pnl_usdt=agg["total_pnl_usdt"],
                growth_delta=gd,
                symbol_deltas=sd if sd else None,
            )
            session.add(row)
            n_insert += 1
    session.commit()
    return n_insert


def fetch_recent_snapshots(session: Session, *, limit: int = 40) -> list[dict[str, Any]]:
    """最近快照（跨策略），按时间倒序。"""
    limit = max(1, min(int(limit), 500))
    q = (
        select(StrategyMetricSnapshot)
        .order_by(StrategyMetricSnapshot.snapshot_at_utc.desc())
        .limit(limit)
    )
    rows = session.execute(q).scalars().all()
    out: list[dict[str, Any]] = []
    for r in rows:
        out.append(
            {
                "snapshot_at_utc": r.snapshot_at_utc.isoformat(),
                "testnet": r.testnet,
                "env": "测试网" if r.testnet else "正式网",
                "strategy_name": r.strategy_name,
                "window_label": r.window_label,
                "period_start_utc": r.period_start_utc.isoformat(),
                "period_end_utc": r.period_end_utc.isoformat(),
                "close_count": r.close_count,
                "win_count": r.win_count,
                "loss_count": r.loss_count,
                "win_rate_pct": float(r.win_rate_pct) if r.win_rate_pct is not None else None,
                "total_pnl_usdt": float(r.total_pnl_usdt),
                "growth_delta": float(r.growth_delta) if r.growth_delta is not None else None,
                "symbol_deltas": r.symbol_deltas,
            }
        )
    return out
