"""
交易机器人可选：在引擎信号变化时调用本地 oMLX，仅写日志，不参与下单。

配置优先级：binance/config.yaml 中 `llm:` 段（见 llm/settings.py）> 环境变量。
  LLM_COMMENTARY、OMLX_BASE_URL、OMLX_MODEL、OMLX_API_KEY
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

from llm.learning_log import append_from_signal_call
from llm.omlx_client import build_snapshot_user_message, explain_engine_signal
from llm.settings import get_learning_config
from strategy.signal import Signal

_PROJECT_ROOT = str(Path(__file__).resolve().parents[1])


def is_llm_commentary_enabled() -> bool:
    v = os.environ.get("LLM_COMMENTARY", "").strip().lower()
    return v in ("1", "true", "yes", "on")


def log_signal_commentary(
    logger: logging.Logger,
    strategy_tag: str,
    symbol: str,
    sig: Signal,
    snapshot: dict[str, Any],
    *,
    binance_testnet: bool = True,
) -> None:
    """请求一行 JSON 说明并写入 logger.info；异常仅 warning，不抛出。"""
    if not is_llm_commentary_enabled():
        return
    if not os.environ.get("OMLX_MODEL", "").strip():
        logger.warning("%s [LLM] 已开启 LLM_COMMENTARY 但未设置 OMLX_MODEL", strategy_tag)
        return
    try:
        text = explain_engine_signal(
            symbol=symbol,
            engine_signal=sig.signal_type.value,
            score=sig.score,
            snapshot=snapshot,
        )
        logger.info("%s [LLM] %s %s", strategy_tag, symbol, text)
        try:
            obj = json.loads(text.strip())
            logger.info(
                "%s [LLM解析] %s summary=%s",
                strategy_tag,
                symbol,
                (obj.get("summary_zh") or "")[:200],
            )
        except json.JSONDecodeError:
            pass
        learn_on, learn_path, testnet_only = get_learning_config(_PROJECT_ROOT)
        if learn_on and (not testnet_only or binance_testnet):
            user_payload = build_snapshot_user_message(
                symbol=symbol,
                engine_signal=sig.signal_type.value,
                score=sig.score,
                snapshot=snapshot,
            )
            append_from_signal_call(learn_path, user_payload, text)
            logger.debug("%s [LLM学习] 已追加样本 → %s", strategy_tag, learn_path)
    except Exception as e:
        logger.warning("%s [LLM] 调用失败（不影响交易）: %s", strategy_tag, e)
