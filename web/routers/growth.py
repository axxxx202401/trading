from __future__ import annotations

import json

from fastapi import APIRouter, Depends

from web.deps import require_token
from web.settings import get_settings

router = APIRouter(prefix="/growth", tags=["growth"])


@router.get("/state")
def growth_state(_: str = Depends(require_token)):
    s = get_settings()
    path = s.trading_root / "data" / "strategy_growth_state.json"
    if not path.is_file():
        return {"exists": False, "data": {}}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return {"exists": True, "data": data}
    except Exception as e:
        return {"exists": False, "error": str(e), "data": {}}
