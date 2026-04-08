"""
将「引擎快照 + 模型回复」追加为 chat 样本，供后续 LoRA 合并进 train.jsonl 再训练。
默认同时写入 PostgreSQL（lora_training_samples）与 jsonl；对账以库为准时可只开 DB。
环境变量：LORA_TRAINING_WRITE_JSONL（默认 true）、LORA_TRAINING_WRITE_DB（默认 true）。
"""

from __future__ import annotations

import json
import logging
import os

from llm.prompts import SYSTEM_TRADING_ASSISTANT

logger = logging.getLogger(__name__)


def _env_on(key: str, default: bool) -> bool:
    v = os.environ.get(key)
    if v is None:
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


def _try_append_training_db(
    sample: dict[str, object], *, source: str = "chat"
) -> None:
    if not _env_on("LORA_TRAINING_WRITE_DB", True):
        return
    try:
        from web.database import SessionLocal
        from web.models import LoraTrainingSample
    except Exception as e:
        logger.debug("[LLM学习] DB 依赖未就绪，跳过: %s", e)
        return
    sess = SessionLocal()
    try:
        sess.add(LoraTrainingSample(source=source, sample=sample))
        sess.commit()
    except Exception as e:
        sess.rollback()
        logger.warning("[LLM学习] 写入 PostgreSQL 失败: %s", e)
    finally:
        sess.close()


def append_chat_sample(
    jsonl_path: str,
    user_payload: str,
    assistant_text: str,
    system_content: str | None = None,
) -> None:
    """写入一行 mlx-lm chat 格式 jsonl。system_content 默认与信号解说一致；复盘样本可传入专用 system。"""
    sys_text = system_content if system_content is not None else SYSTEM_TRADING_ASSISTANT
    messages: list[dict[str, str]] = [
        {"role": "system", "content": sys_text},
        {"role": "user", "content": user_payload},
        {"role": "assistant", "content": assistant_text},
    ]
    sample = {"messages": messages}
    _try_append_training_db(sample, source="chat")
    if not _env_on("LORA_TRAINING_WRITE_JSONL", True):
        return
    line = json.dumps(sample, ensure_ascii=False)
    try:
        os.makedirs(os.path.dirname(jsonl_path) or ".", exist_ok=True)
        with open(jsonl_path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError as e:
        logger.warning("[LLM学习] 写入 jsonl 失败 %s: %s", jsonl_path, e)


def append_from_signal_call(
    jsonl_path: str,
    user_payload: str,
    assistant_text: str | None,
) -> None:
    if not assistant_text or not assistant_text.strip():
        return
    append_chat_sample(jsonl_path, user_payload, assistant_text.strip())
