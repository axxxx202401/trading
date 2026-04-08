"""
统一注入环境变量：先于 ``web.settings`` / ``BinanceConfig`` 等读取。

加载顺序（后者覆盖同名键，便于部署时在项目根放一份覆盖）：

1. ``web/.env``（本地开发习惯）
2. 项目根 ``.env``（部署/CI 常见）

业务约定（详见 ``docs/CONFIGURATION.md``）：

- **密钥与连接串**：优先放在 ``.env``（或环境变量），勿提交仓库。
- **策略结构、Telegram/LLM 非密钥结构**：``binance/config.yaml``。
"""

from __future__ import annotations

from pathlib import Path


def project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def load_project_dotenv(*, root_override: bool = True) -> None:
    """
    将 ``web/.env`` 与根目录 ``.env`` 载入 ``os.environ``。

    :param root_override: 为 True 时，根目录 ``.env`` 中的键会覆盖 ``web/.env`` 里已存在的同名键。
    """
    try:
        from dotenv import load_dotenv
    except ImportError:
        return

    root = project_root()
    web_env = root / "web" / ".env"
    root_env = root / ".env"

    if web_env.is_file():
        load_dotenv(web_env, override=False)
    if root_env.is_file():
        load_dotenv(root_env, override=root_override)
