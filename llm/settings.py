"""
从环境变量、可选 ``LLM_CONFIG_JSON`` 加载 ``llm`` 段，并同步到环境变量（供 omlx_client / trading_commentary 使用）。
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

logger = logging.getLogger(__name__)

_llm_section: dict[str, Any] | None = None


def _llm_dict_from_env() -> dict[str, Any]:
    """用已有 OMLX_* / LLM_* 等环境变量拼出与 YAML 段等价的 dict。"""
    d: dict[str, Any] = {}
    if os.getenv("OMLX_BASE_URL"):
        d["omlx_base_url"] = os.getenv("OMLX_BASE_URL")
    if os.getenv("OMLX_ORIGIN"):
        d["omlx_origin"] = os.getenv("OMLX_ORIGIN")
    if os.getenv("OMLX_MODEL"):
        d["omlx_model"] = os.getenv("OMLX_MODEL")
    if os.getenv("OMLX_API_KEY"):
        d["omlx_api_key"] = os.getenv("OMLX_API_KEY")
    if os.getenv("OMLX_TIMEOUT_SEC"):
        try:
            d["omlx_timeout_sec"] = float(os.environ["OMLX_TIMEOUT_SEC"])
        except (TypeError, ValueError):
            pass
    lc = os.getenv("LLM_COMMENTARY", "").strip().lower()
    if lc in ("1", "true", "yes", "on"):
        d["commentary_enabled"] = True
    elif lc in ("0", "false", "no", "off"):
        d["commentary_enabled"] = False
    td = os.getenv("TELEGRAM_LLM_DIGEST", "").strip().lower()
    if td in ("1", "true", "yes", "on"):
        d["telegram_digest_enabled"] = True
    elif td in ("0", "false", "no", "off"):
        d["telegram_digest_enabled"] = False
    return d


def load_llm_section(_deprecated_config_path: str | None = None) -> dict[str, Any] | None:
    """
    加载 LLM 相关配置并写入 OMLX_* / LLM_COMMENTARY，缓存到本模块。

    优先级：``LLM_CONFIG_JSON``（JSON 对象，可为 ``{\"llm\": {...}}`` 或整段 llm 键）>
    环境变量拼表 > 无配置。
    """
    global _llm_section
    _ = _deprecated_config_path
    _llm_section = None

    llm: dict[str, Any] | None = None
    raw_json = os.getenv("LLM_CONFIG_JSON", "").strip()
    if raw_json:
        try:
            parsed = json.loads(raw_json)
            if isinstance(parsed, dict):
                llm = parsed.get("llm") if isinstance(parsed.get("llm"), dict) else parsed
        except json.JSONDecodeError as e:
            logger.warning("LLM_CONFIG_JSON 解析失败: %s", e)

    if not llm:
        llm = _llm_dict_from_env()

    if not llm:
        return None

    _llm_section = llm
    _apply_llm_to_environ(llm)
    return llm


def _apply_llm_to_environ(llm: dict[str, Any]) -> None:
    ce = llm.get("commentary_enabled")
    if ce is True:
        os.environ["LLM_COMMENTARY"] = "1"
    elif ce is False:
        os.environ["LLM_COMMENTARY"] = "0"

    url = llm.get("omlx_base_url")
    if url is not None and str(url).strip():
        bu = str(url).strip().rstrip("/")
        os.environ["OMLX_BASE_URL"] = bu
        if bu.endswith("/v1"):
            os.environ["OMLX_ORIGIN"] = bu[: -len("/v1")]
        else:
            os.environ["OMLX_ORIGIN"] = bu

    origin_override = llm.get("omlx_origin")
    if origin_override is not None and str(origin_override).strip():
        os.environ["OMLX_ORIGIN"] = str(origin_override).strip().rstrip("/")

    model = llm.get("omlx_model")
    if model is not None and str(model).strip():
        os.environ["OMLX_MODEL"] = str(model).strip()

    key = llm.get("omlx_api_key")
    if key is not None:
        ks = str(key).strip()
        if ks:
            os.environ["OMLX_API_KEY"] = ks

    ots = llm.get("omlx_timeout_sec")
    if ots is not None:
        try:
            os.environ["OMLX_TIMEOUT_SEC"] = str(max(30.0, float(ots)))
        except (TypeError, ValueError):
            pass

    td = llm.get("telegram_digest_enabled")
    if td is True:
        os.environ["TELEGRAM_LLM_DIGEST"] = "1"
    elif td is False:
        os.environ["TELEGRAM_LLM_DIGEST"] = "0"


def get_llm_section() -> dict[str, Any] | None:
    return _llm_section


def get_lora_automation() -> dict[str, Any]:
    """llm.lora_automation：LoRA 定时流水线共用项（须先 load_llm_section）。"""
    if not _llm_section:
        return {}
    la = _llm_section.get("lora_automation")
    return la if isinstance(la, dict) else {}


def get_daily_autoupdate_settings() -> dict[str, Any] | None:
    """
    llm.daily_autoupdate: 由交易主程序后台线程定时跑 daily_lora_update.sh。
    返回 None 表示未启用。须先 load_llm_section。
    force_train_without_new_samples 来自 llm.lora_automation（与 nightly 脚本共用）。
    """
    if not _llm_section:
        return None
    du = _llm_section.get("daily_autoupdate")
    if not du or not isinstance(du, dict):
        return None
    if not du.get("enabled"):
        return None
    hour = int(du.get("hour", 3))
    minute = int(du.get("minute", 30))
    hour = max(0, min(23, hour))
    minute = max(0, min(59, minute))
    force = bool(get_lora_automation().get("force_train_without_new_samples", False))
    return {"hour": hour, "minute": minute, "force": force}


def get_market_context_log_config(project_root: str) -> tuple[bool, str, int, bool]:
    """
    llm.market_context_log：主循环按间隔写入行情+策略参数 NDJSON（非 chat 格式）。
    返回 (是否启用, jsonl 绝对路径, 间隔秒, testnet_only)。
    """
    if not _llm_section:
        return False, "", 900, False
    raw = _llm_section.get("market_context_log")
    if not raw or not isinstance(raw, dict):
        return False, "", 900, False
    if not raw.get("enabled"):
        return False, "", 900, False
    rel = raw.get("jsonl_path") or "data/lora/market_strategy_context.jsonl"
    abs_path = os.path.abspath(os.path.join(project_root, str(rel).lstrip("/")))
    try:
        interval = int(raw.get("interval_sec", 900))
    except (TypeError, ValueError):
        interval = 900
    interval = max(60, min(interval, 86_400))
    testnet_only = bool(raw.get("testnet_only", False))
    return True, abs_path, interval, testnet_only


def get_learning_config(project_root: str) -> tuple[bool, str, bool]:
    """
    返回 (是否开启持续学习, 绝对路径 jsonl, testnet_only)。
    testnet_only=True：仅在币安 testnet 运行时写入；False：主网与测试网都写入。
    """
    if not _llm_section:
        return False, "", False
    learn = _llm_section.get("learning")
    if not learn or not isinstance(learn, dict):
        return False, "", False
    if not learn.get("enabled"):
        return False, "", False
    rel = learn.get("jsonl_path") or "data/lora/train_auto_append.jsonl"
    abs_path = os.path.abspath(os.path.join(project_root, str(rel).lstrip("/")))
    testnet_only = bool(learn.get("testnet_only", False))
    return True, abs_path, testnet_only
