"""Session：优先 Redis，否则进程内字典（仅开发）。"""
from __future__ import annotations

import secrets

from web.settings import get_settings


class SessionStore:
    def create(self, ttl_sec: int = 86400) -> str:
        token = secrets.token_hex(32)
        self.set(token, {"ok": True}, ttl_sec)
        return token

    def get(self, token: str) -> dict | None:
        raise NotImplementedError

    def set(self, token: str, data: dict, ttl_sec: int) -> None:
        raise NotImplementedError

    def delete(self, token: str) -> None:
        raise NotImplementedError


class MemorySessionStore(SessionStore):
    def __init__(self) -> None:
        self._data: dict[str, dict] = {}

    def get(self, token: str) -> dict | None:
        return self._data.get(token)

    def set(self, token: str, data: dict, ttl_sec: int) -> None:
        self._data[token] = data

    def delete(self, token: str) -> None:
        self._data.pop(token, None)


class RedisSessionStore(SessionStore):
    def __init__(self, url: str) -> None:
        import redis

        self._r = redis.Redis.from_url(url, decode_responses=True)

    def get(self, token: str) -> dict | None:
        import json

        raw = self._r.get(f"web:sess:{token}")
        if not raw:
            return None
        try:
            return json.loads(raw)
        except Exception:
            return None

    def set(self, token: str, data: dict, ttl_sec: int) -> None:
        import json

        self._r.setex(f"web:sess:{token}", ttl_sec, json.dumps(data))

    def delete(self, token: str) -> None:
        self._r.delete(f"web:sess:{token}")


def get_session_store() -> SessionStore:
    s = get_settings()
    if s.redis_url:
        try:
            return RedisSessionStore(s.redis_url)
        except Exception:
            pass
    return MemorySessionStore()
