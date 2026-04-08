"""
Web /health 集成测试：需要可用 DATABASE_URL 与可连的 PostgreSQL。

默认跳过；本地或 CI 中显式开启：
  RUN_WEB_INTEGRATION_TESTS=1 pytest tests/test_web_health_integration.py -q
"""
from __future__ import annotations

import os

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("RUN_WEB_INTEGRATION_TESTS", "").strip(),
    reason="设置 RUN_WEB_INTEGRATION_TESTS=1 且配置 DATABASE_URL 后运行",
)


def test_health_returns_status() -> None:
    from fastapi.testclient import TestClient

    from web.app import create_app

    with TestClient(create_app()) as client:
        r = client.get("/api/v1/health")
        assert r.status_code == 200
        body = r.json()
        assert body.get("status") == "ok"
        assert "database" in body
