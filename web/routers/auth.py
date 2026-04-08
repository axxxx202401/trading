from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from web.session_store import get_session_store
from web.settings import get_settings

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginBody(BaseModel):
    password: str


@router.post("/login")
def login(body: LoginBody):
    s = get_settings()
    if body.password != s.web_panel_secret:
        from fastapi import HTTPException

        raise HTTPException(status_code=401, detail="密码错误")
    token = get_session_store().create()
    return {"token": token, "token_type": "Bearer"}
