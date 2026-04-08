"""
Web 控制台应用（FastAPI）。进程由 ``web.cli.run_web`` / ``scripts/start_web.sh`` 拉起。

关闭时会对内嵌交易机器人调用软停止（见 web.services.trading_bot_service）。
"""
from __future__ import annotations

import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

_root = Path(__file__).resolve().parent.parent
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

from engine.logging_bootstrap import setup_project_logging

setup_project_logging(str(_root))

from web.database import SessionLocal, init_schema_and_tables
from web.routers import (
    auth,
    binance_futures_api,
    bot,
    config_api,
    dashboard,
    equity,
    growth,
    journal,
    klines,
    llm_api,
    lora_training,
    runtime_settings,
    stats,
    strategy_db,
    sync,
    trading,
)
from web.settings import get_settings


@asynccontextmanager
async def lifespan(app: FastAPI):
    import logging

    lg = logging.getLogger("web")
    try:
        init_schema_and_tables()
        lg.info("PostgreSQL schema/tables OK (trading_web)")
    except Exception as e:
        lg.error("初始化数据库失败: %s — 请检查 DATABASE_URL 与 PostgreSQL", e)
        raise
    from web.services import lora_web_training as lwt

    lwt.clear_stale_job_state_on_process_start(Path(get_settings().trading_root))
    from web.services import trading_bot_service

    with SessionLocal() as db:
        if trading_bot_service.should_launch_embedded_bot(db):
            r = trading_bot_service.start_bot()
            lg.info("内嵌交易机器人自动启动: %s", r)
        else:
            lg.info("无启用的策略绑定且未配置自动启动，机器人保持停止")
    yield
    from web.services import trading_bot_service

    trading_bot_service.stop_bot()


def create_app() -> FastAPI:
    s = get_settings()
    origins = [o.strip() for o in s.cors_origins.split(",") if o.strip()]
    app = FastAPI(title="Trading Web Panel", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins or ["http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    api = "/api/v1"
    app.include_router(auth.router, prefix=api)
    app.include_router(dashboard.router, prefix=api)
    app.include_router(klines.router, prefix=api)
    app.include_router(journal.router, prefix=api)
    app.include_router(stats.router, prefix=api)
    app.include_router(sync.router, prefix=api)
    app.include_router(config_api.router, prefix=api)
    app.include_router(growth.router, prefix=api)
    app.include_router(llm_api.router, prefix=api)
    app.include_router(lora_training.router, prefix=api)
    app.include_router(trading.router, prefix=api)
    app.include_router(bot.router, prefix=api)
    app.include_router(equity.router, prefix=api)
    app.include_router(strategy_db.router, prefix=api)
    app.include_router(runtime_settings.router, prefix=api)
    app.include_router(binance_futures_api.router, prefix=api)

    @app.get(f"{api}/health")
    def health():
        """存活探测；附带数据库连通性（失败时仍返回 200，便于区分进程存活与依赖降级）。"""
        from sqlalchemy import text

        from web.database import engine

        body: dict = {"status": "ok"}
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            body["database"] = "ok"
        except Exception as e:
            body["database"] = "error"
            body["database_error"] = str(e)[:300]
        return body

    dist = _root / "web" / "frontend" / "dist"
    if dist.is_dir():
        assets = dist / "assets"
        if assets.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

        index_html = dist / "index.html"

        def _safe_under_dist(rel: str) -> Path | None:
            """防止路径穿越；仅允许 dist 内已有文件。"""
            if not rel or rel.startswith(".."):
                return None
            p = (dist / rel).resolve()
            try:
                p.relative_to(dist.resolve())
            except ValueError:
                return None
            return p if p.is_file() else None

        @app.get("/")
        def serve_index():
            if index_html.is_file():
                return FileResponse(index_html)
            raise HTTPException(status_code=404, detail="Frontend not built")

        @app.get("/{full_path:path}")
        def spa_fallback(full_path: str):
            """Vue Router history：非 API、非已有静态文件时回退 index.html，刷新子路径可用。"""
            f = _safe_under_dist(full_path)
            if f is not None:
                return FileResponse(f)
            if index_html.is_file():
                return FileResponse(index_html)
            raise HTTPException(status_code=404, detail="Frontend not built")

    return app


app = create_app()
