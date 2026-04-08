"""
从 binance/config.yaml 的 `llm:` 段加载设置，并同步到环境变量（供 omlx_client / trading_commentary 使用）。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

_llm_section: dict[str, Any] | None = None


def load_llm_section(config_path: str) -> dict[str, Any] | None:
    """读取 YAML 中的 llm 段，写入 OMLX_* / LLM_COMMENTARY，并缓存本模块。"""
    global _llm_section
    _llm_section = None
    p = Path(config_path)
    if not p.is_file():
        return None
    with open(p, encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
    llm = cfg.get("llm")
    if not llm or not isinstance(llm, dict):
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
        # 管理后台与 /admin/api/reload 使用站点根，不含 /v1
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
        else:
            os.environ.pop("OMLX_API_KEY", None)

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
