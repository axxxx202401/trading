"""启动 FastAPI 应用；由 ``main.py`` 默认入口调用（日常请用项目根 ``scripts/start_web.sh``）。"""
from __future__ import annotations


def run_web() -> None:
    import uvicorn

    from web.settings import get_settings

    s = get_settings()
    uvicorn.run("web.app:app", host=s.host, port=s.port)
