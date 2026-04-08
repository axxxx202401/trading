from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from web.deps import require_token
from web.services.config_yaml import backup_and_write, deep_merge, load_yaml_raw, mask_secrets
from web.settings import get_settings

router = APIRouter(prefix="/config", tags=["config"])


class ConfigPut(BaseModel):
    data: dict[str, Any]


@router.get("")
def get_config(_: str = Depends(require_token)):
    s = get_settings()
    path = s.trading_root / "binance" / "config.yaml"
    raw = load_yaml_raw(path)
    return {"path": str(path), "data": mask_secrets(raw)}


@router.put("")
def put_config(body: ConfigPut, _: str = Depends(require_token)):
    s = get_settings()
    path = s.trading_root / "binance" / "config.yaml"
    current = load_yaml_raw(path)
    merged = deep_merge(current if isinstance(current, dict) else {}, body.data)
    bak = backup_and_write(path, merged)
    return {"ok": True, "backup": bak}
