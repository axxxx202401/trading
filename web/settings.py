"""Web 控制台环境配置（与交易主程序同进程时常驻时与机器人共用 ``DATABASE_URL`` 等）。"""
from __future__ import annotations

from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

_TRADING_ROOT = Path(__file__).resolve().parent.parent
# 先 web/.env 再根 .env，后者覆盖同名键（与 ``config.env_bootstrap.load_project_dotenv`` 一致）
_WEB_ENV_FILES = (_TRADING_ROOT / "web" / ".env", _TRADING_ROOT / ".env")


class WebSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_WEB_ENV_FILES,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    trading_root: Path = _TRADING_ROOT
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
