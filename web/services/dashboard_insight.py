"""仪表盘：聚合 PG 流水统计、策略成长状态、最近平仓（供概览页一次加载）。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from web.models import TradeJournalEvent
from web.services.runtime_settings_service import (
    get_effective_db_adaptive,
    get_effective_strategy_growth,
)
from web.services.stats_service import pnl_window_stats
from web.services.strategy_metric_snapshot_service import fetch_recent_snapshots


def _read_testnet_from_yaml(trading_root: Path) -> bool:
    try:
        import yaml

        p = trading_root / "binance" / "config.yaml"
        if not p.is_file():
            return True
        with open(p, encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
        return bool(cfg.get("binance", {}).get("testnet", True))
    except Exception:
        return True


def _learning_hints(testnet: bool, pnl7: dict[str, Any]) -> dict[str, Any]:
    strategies = pnl7.get("strategies") or []
    low_wr: list[str] = []
    for s in strategies:
        wr = s.get("win_rate_pct")
        if wr is not None and float(wr) < 40.0:
            low_wr.append(str(s.get("strategy", "?")))
    return {
        "environment": "testnet" if testnet else "mainnet",
        "strategies_win_rate_below_40pct": low_wr,
        "testnet_zh": (
            "当前为测试网：适合多试错、积累流水样本与快照；手续费与成交与主网有差异，勿直接外推收益。"
            if testnet
            else None
        ),
        "mainnet_zh": (
            "当前为正式网：请控制仓位与杠杆，优先小资金验证；建议启用对账脚本、观察下方策略快照与胜率后再放大。"
            if not testnet
            else None
        ),
    }


def recent_journal_closes(session: Session, limit: int = 15) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit), 200))
    q = (
        select(TradeJournalEvent)
        .where(TradeJournalEvent.event.in_(["CLOSE_FULL", "CLOSE_PARTIAL"]))
        .order_by(TradeJournalEvent.time_utc.desc())
        .limit(limit)
    )
    rows = session.execute(q).scalars().all()
    out: list[dict[str, Any]] = []
    for r in rows:
        out.append(
            {
                "time_utc": r.time_utc.isoformat(),
                "strategy": r.strategy,
                "symbol": r.symbol,
                "side": r.side,
                "event": r.event,
                "pnl_usdt_est": r.pnl_usdt_est,
                "reason": (r.reason or "")[:240],
            }
        )
    return out


def _resolve_state_path(trading_root: Path, state_path: str) -> Path:
    p = Path(state_path)
    if p.is_absolute():
        return p
    return trading_root / p


def tail_market_context_jsonl(trading_root: Path, limit: int = 30) -> dict[str, Any]:
    """
    只读 tail ``market_strategy_context.jsonl``（NDJSON），供仪表盘展示最近快照。
    优先使用 ``llm.market_context_log.jsonl_path``；否则默认 ``data/lora/market_strategy_context.jsonl``。
    """
    limit = max(1, min(int(limit), 100))
    yaml_path = trading_root / "binance" / "config.yaml"
    path_resolved = trading_root / "data" / "lora" / "market_strategy_context.jsonl"
    try:
        from llm.settings import get_market_context_log_config, load_llm_section

        if yaml_path.is_file():
            load_llm_section(str(yaml_path))
        _on, cfg_path, _i, _t = get_market_context_log_config(str(trading_root))
        if cfg_path:
            path_resolved = Path(cfg_path)
        else:
            path_resolved = trading_root / "data" / "lora" / "market_strategy_context.jsonl"
    except Exception:
        path_resolved = trading_root / "data" / "lora" / "market_strategy_context.jsonl"

    p = Path(path_resolved)
    if not p.is_absolute():
        p = (trading_root / p).resolve()
    else:
        p = p.resolve()
    if not p.is_file():
        return {
            "file_exists": False,
            "path_resolved": str(p),
            "records": [],
            "hint": "尚无快照文件。请在 binance/config.yaml 中启用 llm.market_context_log 并运行 main.py。",
        }

    max_bytes = 8 * 1024 * 1024
    try:
        size = p.stat().st_size
    except OSError as e:
        return {"file_exists": False, "path_resolved": str(p), "records": [], "error": str(e)}
    if size > max_bytes:
        return {
            "file_exists": True,
            "path_resolved": str(p),
            "records": [],
            "hint": f"文件超过 {max_bytes // (1024 * 1024)}MB，未解析；请本地归档后查看。",
        }

    try:
        with open(p, encoding="utf-8") as f:
            lines = f.readlines()
    except OSError as e:
        return {"file_exists": True, "path_resolved": str(p), "records": [], "error": str(e)}

    tail = lines[-limit:]
    records: list[dict[str, Any]] = []
    for line in tail:
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                records.append(obj)
        except json.JSONDecodeError:
            records.append({"_parse_error": True, "_line_preview": line[:120]})

    return {
        "file_exists": True,
        "path_resolved": str(p),
        "records": records,
        "total_lines_in_file": len(lines),
        "tail_count": len(records),
    }


def build_dashboard_insight(session: Session, trading_root: Path) -> dict[str, Any]:
    yaml_path = str(trading_root / "binance" / "config.yaml")
    testnet = _read_testnet_from_yaml(trading_root)
    p7 = pnl_window_stats(session, 7)
    p30 = pnl_window_stats(session, 30)
    growth_cfg = get_effective_strategy_growth(session, yaml_path)
    adapt_cfg = get_effective_db_adaptive(session, yaml_path)
    abs_state = _resolve_state_path(trading_root, growth_cfg.state_path)

    growth_state: dict[str, Any] = {
        "path_resolved": str(abs_state),
        "exists": False,
        "deltas": {},
        "updated_utc": None,
        "last_stats": {},
    }
    if abs_state.is_file():
        try:
            with open(abs_state, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                growth_state["exists"] = True
                growth_state["deltas"] = data.get("deltas") or {}
                growth_state["updated_utc"] = data.get("updated_utc")
                meta = data.get("meta") or {}
                growth_state["last_stats"] = meta.get("last_stats") or {}
        except Exception as e:
            growth_state["error"] = str(e)

    snap_err: str | None = None
    snapshots: list[dict[str, Any]] = []
    try:
        snapshots = fetch_recent_snapshots(session, limit=48)
    except Exception as e:
        snap_err = str(e)

    return {
        "testnet": testnet,
        "pnl_7d": p7,
        "pnl_30d": p30,
        "learning_hints": _learning_hints(testnet, p7),
        "strategy_metric_snapshots": snapshots,
        "strategy_metric_snapshots_error": snap_err,
        "adaptive": {
            "strategy_growth_enabled": bool(growth_cfg.enabled),
            "strategy_growth_interval_sec": int(growth_cfg.interval_sec),
            "strategy_growth_min_close_trades": int(growth_cfg.min_close_trades),
            "db_strategy_adaptive_enabled": bool(adapt_cfg.enabled),
        },
        "growth_state": growth_state,
        "recent_closes": recent_journal_closes(session, 15),
        "market_context_tail": tail_market_context_jsonl(trading_root, 30),
    }
