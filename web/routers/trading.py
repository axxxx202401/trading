"""交易机器人启停与 strategies 片段配置（与全量 /config 互补）。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from web.deps import get_db_session, require_token
from web.services import trading_bot_service
from web.services.config_yaml import backup_and_write, deep_merge, load_yaml_raw, mask_secrets
from web.settings import get_settings

router = APIRouter(prefix="/trading", tags=["trading"])


@router.get("/status")
def trading_status(
    db: Session = Depends(get_db_session),
    _: str = Depends(require_token),
):
    out = trading_bot_service.get_status()
    out["last_desired_running"] = trading_bot_service.get_desired_running_state(db)
    return out


@router.post("/start")
def trading_start(
    db: Session = Depends(get_db_session),
    _: str = Depends(require_token),
):
    r = trading_bot_service.start_bot()
    if r.get("ok") or r.get("error") == "already_running":
        trading_bot_service.set_desired_running(db, True)
    return r


@router.post("/stop")
def trading_stop(
    db: Session = Depends(get_db_session),
    _: str = Depends(require_token),
):
    r = trading_bot_service.stop_bot()
    if r.get("ok") or r.get("error") == "not_running":
        trading_bot_service.set_desired_running(db, False)
    return r


@router.post("/restart")
def trading_restart(
    db: Session = Depends(get_db_session),
    _: str = Depends(require_token),
):
    """内嵌机器人：停止后立刻重启，重新执行 load_bot_runtime；无需重启整个 Web/uvicorn。"""
    r = trading_bot_service.restart_bot()
    if r.get("ok") or r.get("error") == "already_running":
        trading_bot_service.set_desired_running(db, True)
    return r


class StrategiesPut(BaseModel):
    """与 config.yaml 中 strategies 结构一致的部分更新（如 swing.enabled、scalp.scan_interval）。"""
    data: dict[str, Any]


@router.get("/strategies")
def get_strategies(_: str = Depends(require_token)):
    s = get_settings()
    path = s.trading_root / "binance" / "config.yaml"
    raw = load_yaml_raw(path)
    if not isinstance(raw, dict):
        raw = {}
    strat = raw.get("strategies")
    if strat is None:
        strat = {}
    return {
        "path": str(path),
        "strategies": mask_secrets(strat) if isinstance(strat, dict) else strat,
        "strategy_source": raw.get("strategy_source", "database"),
    }


@router.put("/strategies")
def put_strategies(body: StrategiesPut, _: str = Depends(require_token)):
    s = get_settings()
    path = s.trading_root / "binance" / "config.yaml"
    current = load_yaml_raw(path)
    if not isinstance(current, dict):
        current = {}
    src = str(current.get("strategy_source", "database")).strip().lower()
    if src == "database":
        raise HTTPException(
            400,
            "当前 strategy_source=database，策略由 PostgreSQL 管理，请勿通过本接口写入 YAML；请使用「策略库」页面。",
        )
    base_strat = current.get("strategies")
    if not isinstance(base_strat, dict):
        base_strat = {}
    merged_strat = deep_merge(base_strat, body.data if isinstance(body.data, dict) else {})
    merged = dict(current)
    merged["strategies"] = merged_strat
    bak = backup_and_write(path, merged)
    return {"ok": True, "backup": bak}


class LlmPut(BaseModel):
    """与 config.yaml 中 llm 段一致的嵌套部分更新（deep_merge）。"""
    data: dict[str, Any]


@router.get("/llm")
def get_llm(_: str = Depends(require_token)):
    s = get_settings()
    path = s.trading_root / "binance" / "config.yaml"
    raw = load_yaml_raw(path)
    if not isinstance(raw, dict):
        raw = {}
    llm = raw.get("llm")
    if llm is None:
        llm = {}
    return {
        "path": str(path),
        "llm": mask_secrets(llm) if isinstance(llm, dict) else llm,
    }


@router.put("/llm")
def put_llm(body: LlmPut, _: str = Depends(require_token)):
    s = get_settings()
    path = s.trading_root / "binance" / "config.yaml"
    current = load_yaml_raw(path)
    if not isinstance(current, dict):
        current = {}
    base_llm = current.get("llm")
    if not isinstance(base_llm, dict):
        base_llm = {}
    merged_llm = deep_merge(base_llm, body.data if isinstance(body.data, dict) else {})
    merged = dict(current)
    merged["llm"] = merged_llm
    bak = backup_and_write(path, merged)
    return {"ok": True, "backup": bak}
