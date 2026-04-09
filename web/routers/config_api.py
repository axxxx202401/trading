from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from web.deps import get_db_session, require_token
from web.services.config_yaml import mask_secrets
from web.services.runtime_settings_service import get_merged_config, update_merged_config
from web.settings import get_settings

router = APIRouter(prefix="/config", tags=["config"])


class ConfigPut(BaseModel):
    data: dict[str, Any]


@router.get("")
def get_config(
    db: Session = Depends(get_db_session),
    _: str = Depends(require_token),
):
    s = get_settings()
    merged = get_merged_config(db)
    return {
        "source": "postgresql+env",
        "trading_root": str(s.trading_root),
        "data": mask_secrets(merged),
    }


@router.put("")
def put_config(
    body: ConfigPut,
    db: Session = Depends(get_db_session),
    _: str = Depends(require_token),
):
    update_merged_config(db, body.data if isinstance(body.data, dict) else {})
    return {"ok": True}
