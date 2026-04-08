"""本地 LLM 辅助层：调用 oMLX 等 OpenAI 兼容端点，不参与实盘下单决策。"""

from __future__ import annotations

from llm.omlx_client import (
    OMLXClient,
    build_snapshot_user_message,
    explain_engine_signal,
)

__all__ = ["OMLXClient", "build_snapshot_user_message", "explain_engine_signal"]
