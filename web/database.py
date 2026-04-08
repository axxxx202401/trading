from __future__ import annotations

from sqlalchemy import MetaData, create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from web.settings import get_settings

SCHEMA = "trading_web"


class Base(DeclarativeBase):
    metadata = MetaData(schema=SCHEMA)


def _engine():
    s = get_settings()
    return create_engine(
        s.database_url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=10,
    )


engine = _engine()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_schema_and_tables() -> None:
    """开发/首次部署：创建 schema 与表（生产可用 Alembic 替代）。"""
    from sqlalchemy import text

    from web import models  # noqa: F401
    from web.services.strategy_seed import seed_baseline_strategy_templates_if_empty
    from web.settings import get_settings

    with engine.connect() as conn:
        conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}"))
        conn.commit()
    Base.metadata.create_all(bind=engine)

    s = get_settings()
    with SessionLocal() as db:
        try:
            seed_baseline_strategy_templates_if_empty(db, s.trading_root)
            from web.services.runtime_settings_service import ensure_runtime_settings_row

            ensure_runtime_settings_row(db)
        except Exception:
            db.rollback()
            raise
