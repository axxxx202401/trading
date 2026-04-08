"""
Web 路由烟测：不启动 lifespan（不连 PostgreSQL），仅校验应用已注册关键路由。
"""
from __future__ import annotations


def test_create_app_registers_health_route() -> None:
    from web.app import create_app

    app = create_app()
    paths = {getattr(r, "path", "") for r in app.routes}
    assert "/api/v1/health" in paths
    assert "/api/v1/runtime-settings" in paths
