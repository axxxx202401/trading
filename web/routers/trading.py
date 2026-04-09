"""交易机器人启停与 strategies / llm 片段（运行时配置存 PostgreSQL）。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from web.deps import get_db_session, require_token
from web.services import trading_bot_service
from web.services.config_yaml import deep_merge, mask_secrets
from web.services.runtime_settings_service import get_merged_config, update_merged_config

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
    """兼容旧客户端：策略权威在 PostgreSQL，写入将被拒绝。"""

    data: dict[str, Any]


@router.get("/strategies")
def get_strategies(
    db: Session = Depends(get_db_session),
    _: str = Depends(require_token),
):
    m = get_merged_config(db)
    return {
        "source": "postgresql",
        "strategy_source": m.get("strategy_source", "database"),
        "note": "可执行策略由 strategy_templates 与 symbol_strategy_bindings 维护",
    }


@router.put("/strategies")
def put_strategies(body: StrategiesPut, _: str = Depends(require_token)):
    raise HTTPException(
        400,
        "策略仅由 PostgreSQL 管理，请使用「策略库」页面或 API /strategy-db/*。",
    )


class LlmPut(BaseModel):
    """与运行时 ``llm`` 段一致的嵌套部分更新（写入 trading_runtime_settings）。"""

    data: dict[str, Any]


@router.get("/llm")
def get_llm(
    db: Session = Depends(get_db_session),
    _: str = Depends(require_token),
):
    m = get_merged_config(db)
    llm = m.get("llm")
    if not isinstance(llm, dict):
        llm = {}
    return {
        "source": "postgresql+env",
        "llm": mask_secrets(llm),
    }


@router.put("/llm")
def put_llm(
    body: LlmPut,
    db: Session = Depends(get_db_session),
    _: str = Depends(require_token),
):
    m = get_merged_config(db)
    base = m.get("llm")
    if not isinstance(base, dict):
        base = {}
    merged_llm = deep_merge(
        base,
        body.data if isinstance(body.data, dict) else {},
    )
    update_merged_config(db, {"llm": merged_llm})
    return {"ok": True}
