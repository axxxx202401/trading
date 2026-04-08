"""
Telegram 相关环境变量 → 与 ``binance/config.yaml`` 的 ``telegram:`` 段同结构的 dict，
供 ``web.services.runtime_settings_service.get_merged_config`` 最后合并：**覆盖 YAML 与 PostgreSQL**。
"""
from __future__ import annotations

import json
import os
from typing import Any


def _env_truthy(name: str) -> bool | None:
    v = os.getenv(name)
    if v is None or not str(v).strip():
        return None
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def alerts_subdict_from_env() -> dict[str, Any]:
    """``telegram.alerts`` 形状的字典；仅包含已设置的环境变量键。"""
    out: dict[str, Any] = {}
    v = _env_truthy("TELEGRAM_ALERTS_ENABLED")
    if v is not None:
        out["enabled"] = v
    v = _env_truthy("TELEGRAM_ALERTS_WS_DISCONNECT")
    if v is not None:
        out["ws_disconnect"] = v
    s = (os.getenv("TELEGRAM_ALERTS_WS_COOLDOWN_SEC") or "").strip()
    if s:
        try:
            out["ws_cooldown_sec"] = float(s)
        except ValueError:
            pass
    s = (os.getenv("TELEGRAM_ALERTS_DAILY_LOSS_THRESHOLD_USDT") or "").strip()
    if s:
        try:
            out["daily_loss_threshold_usdt"] = float(s)
        except ValueError:
            pass
    s = (os.getenv("TELEGRAM_ALERTS_MAIN_LOOP_ERRORS_BEFORE_NOTIFY") or "").strip()
    if s:
        try:
            out["main_loop_errors_before_notify"] = max(1, int(s))
        except ValueError:
            pass
    s = (os.getenv("TELEGRAM_ALERTS_MAIN_LOOP_ERROR_WINDOW_SEC") or "").strip()
    if s:
        try:
            out["main_loop_error_window_sec"] = float(s)
        except ValueError:
            pass
    return out


def telegram_block_from_env() -> dict[str, Any]:
    """
    顶层 ``telegram:`` 键；与 YAML 合并时由 ``_deep_merge`` 后传入，故 **env 层最后合并则优先**。
    """
    out: dict[str, Any] = {}
    t = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()
    if t:
        out["bot_token"] = t
    c = (os.getenv("TELEGRAM_CHAT_ID") or "").strip()
    if c:
        out["chat_id"] = c
    v = _env_truthy("TELEGRAM_ENABLED")
    if v is not None:
        out["enabled"] = v
    v = _env_truthy("TELEGRAM_COMMANDS_ENABLED")
    if v is not None:
        out["commands_enabled"] = v
    v = _env_truthy("TELEGRAM_LLM_CHAT_ENABLED")
    if v is not None:
        out["llm_chat_enabled"] = v
    raw = (os.getenv("TELEGRAM_NOTIFY_JSON") or "").strip()
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                out["notify"] = parsed
        except json.JSONDecodeError:
            pass
    alerts = alerts_subdict_from_env()
    if alerts:
        out["alerts"] = alerts
    return out
