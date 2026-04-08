"""
进程入口：加载环境变量、初始化日志，并在 ``__main__`` 中分支 Web / 独立机器人。

业务实现见 ``engine.strategy_instance``、``engine.multi_strategy_bot``、``engine.bot_runtime``。

**推荐启动**：在项目根执行 ``scripts/start_web.sh``（经本文件 → ``web/cli.run_web``）。

**仅调试**：``TRADING_STANDALONE_BOT=1`` 再执行 ``python main.py``（见文件末尾）。
"""
from __future__ import annotations

import os
import sys

# 使机器人进程能读取 DATABASE_URL 等（流水/LoRA 样本写 PG）；未安装 dotenv 时忽略。
try:
    from dotenv import load_dotenv

    _proj = os.path.dirname(os.path.abspath(__file__))
    load_dotenv(os.path.join(_proj, "web", ".env"))
    load_dotenv(os.path.join(_proj, ".env"))
except ImportError:
    pass


def _check_core_dependencies() -> None:
    """在导入 binance/engine 之前检查最小依赖，避免含糊的 ModuleNotFoundError。"""
    try:
        import requests  # noqa: F401
    except ImportError:
        root = os.path.dirname(os.path.abspath(__file__))
        print(
            "错误: 未安装 Python 依赖（例如 requests）。\n"
            f"请在项目根激活 venv 后执行:\n"
            f"  pip install -r {os.path.join(root, 'requirements-web.txt')}\n"
            "开发环境可改用: pip install -r requirements-dev.txt\n",
            file=sys.stderr,
        )
        raise SystemExit(1) from None


_check_core_dependencies()

from engine.bot_runtime import load_bot_runtime, run_standalone_bot
from engine.logging_bootstrap import get_main_logger, setup_project_logging
from engine.multi_strategy_bot import MultiStrategyBot

_PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
setup_project_logging(_PROJECT_ROOT)
logger = get_main_logger()

__all__ = [
    "MultiStrategyBot",
    "load_bot_runtime",
    "logger",
    "run_standalone_bot",
]


if __name__ == "__main__":
    _standalone = os.environ.get("TRADING_STANDALONE_BOT", "").strip().lower() in (
        "1",
        "true",
        "yes",
        "on",
    )
    if _standalone:
        logger.warning(
            "TRADING_STANDALONE_BOT：纯机器人模式（无 Web）。"
            "生产环境请用 scripts/start_web.sh 启动控制台。",
        )
        run_standalone_bot()
    else:
        from web.cli import run_web

        run_web()
