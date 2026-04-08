from __future__ import annotations

from collections.abc import Generator

from fastapi import Header, HTTPException
from sqlalchemy.orm import Session

from web.database import get_db
from web.session_store import get_session_store


def require_token(authorization: str | None = Header(None)) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="未登录")
    token = authorization.replace("Bearer ", "").strip()
    if not token:
        raise HTTPException(status_code=401, detail="未登录")
    store = get_session_store()
    data = store.get(token)
    if not data or not data.get("ok"):
        raise HTTPException(status_code=401, detail="会话无效")
    return token


def get_db_session() -> Generator[Session, None, None]:
    yield from get_db()
