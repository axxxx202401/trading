"""Web 控制台环境配置（与交易主程序分离进程）。"""
from __future__ import annotations

from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# 固定读 web 目录下的 .env，避免从项目根启动 uvicorn 时 cwd 不同而读不到配置、落回默认 postgres 账号
_WEB_ENV = Path(__file__).resolve().parent / ".env"


class WebSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_WEB_ENV,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    trading_root: Path = Path(__file__).resolve().parent.parent
    database_url: str = "postgresql+psycopg2://postgres:postgres@127.0.0.1:5432/trading"
    redis_url: str | None = "redis://127.0.0.1:6379/0"
    web_panel_secret: str = "change-me-in-production"
    host: str = "127.0.0.1"
    port: int = 8765
    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173"
    # 可选：互联网搜索。未设置时默认用 DuckDuckGo（无需密钥）；设置后优先用 Tavily（更适合 LLM）
    tavily_api_key: str | None = None
    # True：Web 进程启动时自动拉起内嵌机器人；若用户在「交易机器人」页保存过启停偏好（PostgreSQL sync_state），则以数据库为准
    trading_bot_autostart: bool = False
    # 可选：LoRA 训练用 Python 绝对路径（须已 pip install mlx-lm；解决 conda 默认 3.13 下 metallib 失败）
    mlx_python: str | None = Field(
        default=None,
        validation_alias=AliasChoices("MLX_PYTHON", "mlx_python"),
    )


def get_settings() -> WebSettings:
    return WebSettings()
