#!/usr/bin/env python3
"""
调用 oMLX 管理后台 /admin/api/reload（与网页 Reload 一致）。
通过 Session 跟随 /admin/auto-login，正确保存 Cookie。

环境变量：OMLX_ORIGIN（如 http://127.0.0.1:8003）、OMLX_API_KEY（须为主密钥）
退出码：0 成功，1 失败
"""
from __future__ import annotations

import os
import sys


def main() -> int:
    try:
        import requests
    except ImportError:
        print("omlx_admin_reload: 需要 requests（pip install requests）", file=sys.stderr)
        return 1

    origin = (os.environ.get("OMLX_ORIGIN") or "").strip().rstrip("/")
    if not origin:
        bu = (os.environ.get("OMLX_BASE_URL") or "http://127.0.0.1:8003/v1").strip().rstrip("/")
        origin = bu[: -len("/v1")] if bu.endswith("/v1") else bu
    key = (os.environ.get("OMLX_API_KEY") or "").strip()
    if not key:
        print("omlx_admin_reload: 未设置 OMLX_API_KEY", file=sys.stderr)
        return 1

    s = requests.Session()
    s.headers.update({"User-Agent": "trading-bot-omlx-reload/1.0"})

    try:
        r1 = s.get(
            f"{origin}/admin/auto-login",
            params={"key": key, "redirect": "/admin/dashboard"},
            timeout=30,
        )
    except requests.RequestException as e:
        print(f"omlx_admin_reload: auto-login 连接失败 {origin} — {e}", file=sys.stderr)
        print("提示: 菜单栏是否已 Start Server？", file=sys.stderr)
        return 1

    if r1.status_code not in (200, 302, 301):
        print(
            f"omlx_admin_reload: auto-login HTTP {r1.status_code}（密钥须为 oMLX 主密钥）",
            file=sys.stderr,
        )
        return 1

    if "omlx_admin_session" not in s.cookies:
        print(
            "omlx_admin_reload: 未拿到管理 Cookie（omlx_admin_session）。"
            "密钥错误、非主密钥，或 oMLX 未配置 API 密钥。",
            file=sys.stderr,
        )
        return 1

    try:
        r2 = s.post(
            f"{origin}/admin/api/reload",
            json={},
            timeout=120,
        )
    except requests.RequestException as e:
        print(f"omlx_admin_reload: POST reload 失败 — {e}", file=sys.stderr)
        return 1

    if r2.status_code == 200:
        try:
            body = r2.json()
        except Exception:
            body = r2.text[:300]
        print(f"omlx_admin_reload: OK {body}")
        return 0

    print(
        f"omlx_admin_reload: /admin/api/reload HTTP {r2.status_code} {r2.text[:500]}",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
