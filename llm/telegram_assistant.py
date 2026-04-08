"""
Telegram 与交易助手同源：oMLX + function calling（账户/流水/币安行情/联网搜索）。

依赖：项目根在 sys.path；`web/.env` 中 DATABASE_URL（流水工具）；`binance/config.yaml` 中 llm 段。
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

logger = logging.getLogger(__name__)


def run_telegram_assistant(user_text: str, project_root: str) -> str:
    """
    单次用户消息 → 多轮 tools → 最终回复文本。
    project_root: main.py 所在仓库根目录绝对路径。
    """
    text = (user_text or "").strip()
    if not text:
        return "（空消息）"

    root = Path(project_root).resolve()
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))

    cfg_yaml = root / "binance" / "config.yaml"
    try:
        from llm.settings import load_llm_section

        load_llm_section(str(cfg_yaml))
    except Exception as e:
        logger.warning("Telegram LLM: load_llm_section: %s", e)

    try:
        from llm.omlx_client import OMLXClient
        from web.database import SessionLocal
        from web.services.llm_context import build_messages_for_chat
        from web.services.llm_tools import run_chat_with_tools
    except Exception as e:
        logger.exception("Telegram LLM: import failed")
        return f"助手模块加载失败（需安装 Web 依赖并配置 web/.env）: {e}"

    db = SessionLocal()
    try:
        msgs = build_messages_for_chat(
            db,
            [{"role": "user", "content": text}],
            include_context=False,
            context_hours=24,
            trading_root=root,
            include_account=False,
            use_tools=True,
        )
        client = OMLXClient()
        out = run_chat_with_tools(
            client,
            msgs,
            root,
            db,
            temperature=0.2,
            max_tokens=8192,
        )
        out = (out or "").strip()
        return out if out else "（模型无返回）"
    except Exception as e:
        logger.exception("Telegram LLM: run_chat_with_tools")
        return f"对话失败: {e}"
    finally:
        db.close()
