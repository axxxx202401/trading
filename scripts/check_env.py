#!/usr/bin/env python3
"""
环境与依赖自检：Python 版本、关键包、配置文件、DATABASE_URL 是否可读。

用法（项目根）::

    python3 scripts/check_env.py
    python3 scripts/check_env.py --strict   # 尝试连接 PostgreSQL（需已建库）
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _ok(msg: str) -> None:
    print(f"[ok] {msg}")


def _fail(msg: str) -> None:
    print(f"[!!] {msg}", file=sys.stderr)


def _has_module(name: str) -> bool:
    return importlib.util.find_spec(name) is not None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--strict", action="store_true", help="尝试 SELECT 1 连接数据库")
    args = ap.parse_args()
    code = 0

    py = sys.version_info
    if py < (3, 10):
        _fail(f"Python 建议 >= 3.10，当前 {py.major}.{py.minor}")
        code = 1
    else:
        _ok(f"Python {py.major}.{py.minor}.{py.micro}")

    for pkg in ("requests", "yaml", "fastapi", "uvicorn", "sqlalchemy", "psycopg2"):
        if _has_module(pkg):
            _ok(f"import {pkg}")
        else:
            _fail(f"缺少包: {pkg}（pip install -r requirements-web.txt）")
            code = 1

    cfg = ROOT / "binance" / "config.yaml"
    if cfg.is_file():
        _ok(f"config 存在: {cfg}")
    else:
        _fail(f"未找到 {cfg}（可从 config.yaml.example 复制）")
        code = 1

    env_web = ROOT / "web" / ".env"
    if env_web.is_file():
        _ok(f"web/.env 存在: {env_web}")
    else:
        _fail(f"建议创建 {env_web}（见 web/.env.example）")
        code = 1

    # 加载根目录与 web .env 到 os.environ（与 main 一致）
    try:
        from dotenv import load_dotenv

        load_dotenv(env_web)
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass

    db_url = (os.environ.get("DATABASE_URL") or "").strip()
    if db_url:
        _ok("DATABASE_URL 已设置（值已隐藏）")
    else:
        _fail("DATABASE_URL 未设置：流水与 Web 策略库需要 PostgreSQL")
        code = 1

    if args.strict and db_url:
        try:
            from sqlalchemy import create_engine, text

            eng = create_engine(db_url, pool_pre_ping=True)
            with eng.connect() as c:
                c.execute(text("SELECT 1"))
            _ok("PostgreSQL 连接成功 (SELECT 1)")
        except Exception as e:
            _fail(f"数据库连接失败: {e}")
            code = 1

    return code


if __name__ == "__main__":
    raise SystemExit(main())
