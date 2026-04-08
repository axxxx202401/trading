"""
Telegram 通知可选追加一行本地 oMLX 摘要（不参与下单）。

配置：binance/config.yaml 中 llm.telegram_digest_enabled: true（须已配置 omlx_*）。
"""

from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)


def is_telegram_digest_enabled() -> bool:
    env = os.environ.get("TELEGRAM_LLM_DIGEST", "").strip().lower()
    if env in ("1", "true", "yes", "on"):
        return True
    if env in ("0", "false", "no", "off"):
        return False
    try:
        from llm.settings import get_llm_section

        sec = get_llm_section()
        if sec and bool(sec.get("telegram_digest_enabled", False)):
            return True
    except Exception:
        pass
    return False


def enrich_telegram_message(raw: str, event_key: str = "trade") -> str:
    """
    在 raw 后追加「🤖」开头的短摘要；失败则返回原文。
    """
    raw = (raw or "").strip()
    if not raw or not is_telegram_digest_enabled():
        return raw
    if not os.environ.get("OMLX_MODEL", "").strip():
        logger.debug("[TG-LLM] 未设置 OMLX_MODEL，跳过摘要")
        return raw
    try:
        from llm.omlx_client import OMLXClient

        client = OMLXClient(timeout_sec=20.0)
        digest = client.chat(
            [
                {
                    "role": "system",
                    "content": (
                        "你是交易记录员。将用户给出的系统通知压缩为不超过3行中文，"
                        "只陈述事实与数字，不给出任何投资建议或预测。"
                    ),
                },
                {
                    "role": "user",
                    "content": f"[事件类型:{event_key}]\n{raw[:3500]}",
                },
            ],
            temperature=0.15,
            max_tokens=256,
        )
        d = (digest or "").strip()
        if not d:
            return raw
        return raw + "\n---\n🤖 " + d
    except Exception as e:
        logger.debug("[TG-LLM] 摘要失败（不影响发送）: %s", e)
        return raw
