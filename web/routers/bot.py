"""机器人控制中心 API — 状态/持仓/信号/启停/紧急平仓。"""
from __future__ import annotations

import logging
import time
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from web.deps import get_db_session, require_token
from web.services import trading_bot_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/bot", tags=["bot"])


def _get_bot_instance():
    """安全获取内嵌机器人实例，未运行时返回 None。"""
    with trading_bot_service._bot_lock:
        return trading_bot_service._bot_instance


@router.get("/status")
def bot_status(
    db: Session = Depends(get_db_session),
    _: str = Depends(require_token),
) -> dict[str, Any]:
    """完整机器人状态：运行/持仓数/策略数/启动时间/风控参数。"""
    base = trading_bot_service.get_status()
    base["last_desired_running"] = trading_bot_service.get_desired_running_state(db)

    bot = _get_bot_instance()
    if bot is None:
        base["strategies"] = []
        base["active_positions"] = 0
        base["uptime_seconds"] = 0
        return base

    start_ts = getattr(bot, "_start_ts", None)
    base["uptime_seconds"] = int(time.time() - start_ts) if start_ts else 0
    base["testnet"] = getattr(bot.config, "testnet", True)

    strats = []
    for inst in getattr(bot, "strategies", []):
        p = inst.profile
        syms = list(p.symbols) if p.symbols else []
        strats.append({
            "strategy_key": p.strategy_key,
            "symbols": syms,
            "capital": p.capital,
            "name": p.name,
        })
    base["strategies"] = strats

    occupied = dict(getattr(bot.coordinator, "occupied_symbols", {}))
    base["active_positions"] = len(occupied)
    base["occupied_symbols"] = occupied

    return base


@router.post("/start")
def bot_start(
    db: Session = Depends(get_db_session),
    _: str = Depends(require_token),
) -> dict[str, Any]:
    """启动内嵌机器人。"""
    r = trading_bot_service.start_bot()
    if r.get("ok") or r.get("error") == "already_running":
        trading_bot_service.set_desired_running(db, True)
    return r


@router.post("/stop")
def bot_stop(
    db: Session = Depends(get_db_session),
    _: str = Depends(require_token),
) -> dict[str, Any]:
    """停止内嵌机器人。"""
    r = trading_bot_service.stop_bot()
    if r.get("ok") or r.get("error") == "not_running":
        trading_bot_service.set_desired_running(db, False)
    return r


@router.post("/restart")
def bot_restart(
    db: Session = Depends(get_db_session),
    _: str = Depends(require_token),
) -> dict[str, Any]:
    """重启内嵌机器人（先停后启，重新加载策略配置）。"""
    r = trading_bot_service.restart_bot()
    if r.get("ok") or r.get("error") == "already_running":
        trading_bot_service.set_desired_running(db, True)
    return r


@router.get("/positions")
def bot_positions(_: str = Depends(require_token)) -> dict[str, Any]:
    """实时持仓列表 + 浮动盈亏。"""
    bot = _get_bot_instance()
    if bot is None:
        return {"running": False, "positions": []}

    positions: list[dict[str, Any]] = []
    try:
        raw = bot.client.get_positions()
        for p in raw:
            amt = float(p.get("positionAmt", 0))
            if amt == 0:
                continue
            entry = float(p.get("entryPrice", 0))
            mark = float(p.get("markPrice", 0))
            unrealized = float(p.get("unRealizedProfit", 0))
            positions.append({
                "symbol": p.get("symbol", ""),
                "side": "LONG" if amt > 0 else "SHORT",
                "qty": abs(amt),
                "entry_price": entry,
                "mark_price": mark,
                "unrealized_pnl": unrealized,
                "leverage": int(p.get("leverage", 1)),
                "margin_type": p.get("marginType", ""),
            })
    except Exception:
        logger.warning("获取持仓失败", exc_info=True)

    return {"running": True, "positions": positions}


@router.get("/signals")
def bot_signals(_: str = Depends(require_token)) -> dict[str, Any]:
    """各品种最近一次信号快照。"""
    bot = _get_bot_instance()
    if bot is None:
        return {"running": False, "signals": []}

    signals: list[dict[str, Any]] = []
    for inst in getattr(bot, "strategies", []):
        cache = getattr(inst, "_last_signals", {})
        for sym, sig in cache.items():
            signals.append({
                "strategy": inst.profile.strategy_key,
                "symbol": sym,
                "signal_type": sig.signal_type.value if hasattr(sig, "signal_type") else str(sig),
                "score": getattr(sig, "score", 0),
                "price": getattr(sig, "price", 0),
                "timestamp": getattr(sig, "timestamp", 0),
                "reason": getattr(sig, "reason", ""),
            })

    return {"running": True, "signals": signals}


@router.get("/risk")
def bot_risk(_: str = Depends(require_token)) -> dict[str, Any]:
    """风控状态汇总。"""
    bot = _get_bot_instance()
    if bot is None:
        return {"running": False, "risk": {}}

    risk_data: list[dict[str, Any]] = []
    for inst in getattr(bot, "strategies", []):
        guard = getattr(inst, "guard", None)
        if guard is None:
            continue
        risk_data.append({
            "strategy": inst.profile.strategy_key,
            **guard.status(),
        })

    return {"running": True, "risk": risk_data}


# ---------------------------------------------------------------------------
# 单合约独立控制
# ---------------------------------------------------------------------------


@router.get("/instances")
def bot_instances(_: str = Depends(require_token)) -> dict[str, Any]:
    """列出所有运行中的策略实例及其状态。"""
    bot = _get_bot_instance()
    if bot is None:
        return {"running": False, "instances": []}
    return {"running": True, "instances": bot.list_instances_status()}


@router.post("/instances/{symbol}/pause")
def pause_instance(symbol: str, _: str = Depends(require_token)) -> dict[str, Any]:
    """暂停指定合约的扫描（保留持仓和挂单）。"""
    bot = _get_bot_instance()
    if bot is None:
        return {"ok": False, "error": "bot_not_running"}
    sym = symbol.strip().upper()
    ok = bot.pause_symbol(sym)
    if not ok:
        return {"ok": False, "error": f"instance_not_found: {sym}"}
    return {"ok": True, "symbol": sym, "paused": True}


@router.post("/instances/{symbol}/resume")
def resume_instance(symbol: str, _: str = Depends(require_token)) -> dict[str, Any]:
    """恢复指定合约的扫描。"""
    bot = _get_bot_instance()
    if bot is None:
        return {"ok": False, "error": "bot_not_running"}
    sym = symbol.strip().upper()
    ok = bot.resume_symbol(sym)
    if not ok:
        return {"ok": False, "error": f"instance_not_found: {sym}"}
    return {"ok": True, "symbol": sym, "paused": False}
