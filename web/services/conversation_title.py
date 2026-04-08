"""从用户首条消息生成会话列表标题（截断、去换行）。"""
from __future__ import annotations

import re

# 与侧边栏单行展示匹配；DB 字段为 String(256)
_MAX_TITLE_LEN = 64

# 视为「未自定义」的占位标题，列表展示时用首条用户消息替换
DEFAULT_CONVERSATION_TITLES = frozenset({"对话", "新对话"})


def conversation_title_from_user_text(text: str | None) -> str:
    if not text:
        return "对话"
    s = text.strip()
    if not s:
        return "对话"
    s = re.sub(r"[\r\n]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) > _MAX_TITLE_LEN:
        s = s[: _MAX_TITLE_LEN - 1] + "…"
    return s


def display_title(stored: str | None, first_user_content: str | None) -> str:
    """列表展示用：占位标题则用首条用户消息，否则用已存标题。"""
    t = (stored or "").strip()
    if t and t not in DEFAULT_CONVERSATION_TITLES:
        return t
    derived = conversation_title_from_user_text(first_user_content)
    return derived
