"""运行时配置 API：DB + YAML 合并结果读写。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from web.database import get_db
from web.services import runtime_settings_service as rs
from web.services.telegram_notify_catalog import catalog_as_json

router = APIRouter(prefix="/runtime-settings", tags=["runtime-settings"])


class RuntimeSettingsPatch(BaseModel):
    """部分更新：与现有 DB.config 深度合并。"""
    config: dict[str, Any] = Field(default_factory=dict)


@router.get("")
def get_runtime_settings(
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from web.settings import get_settings

    root = get_settings().trading_root
    yaml_path = str(root / "binance" / "config.yaml")
    merged = rs.get_merged_config(db, yaml_path)
    raw_db = rs.get_raw_db_config(db)
    return {
        "merged": merged,
        "database_patch": raw_db,
        "yaml_path": yaml_path,
        "telegram_notify_catalog": catalog_as_json(),
    }


@router.put("")
def put_runtime_settings(
    body: RuntimeSettingsPatch,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if not isinstance(body.config, dict):
        raise HTTPException(400, "config 须为对象")
    rs.update_merged_config(db, body.config)
    from web.settings import get_settings

    root = get_settings().trading_root
    yaml_path = str(root / "binance" / "config.yaml")
    return {
        "ok": True,
        "merged": rs.get_merged_config(db, yaml_path),
    }
