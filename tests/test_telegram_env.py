"""config.telegram_env：环境变量 → telegram 段字典。"""
from __future__ import annotations

import json

import pytest

from config.telegram_env import alerts_subdict_from_env, telegram_block_from_env


def test_telegram_block_from_env_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    for k in (
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_CHAT_ID",
        "TELEGRAM_ENABLED",
        "TELEGRAM_LLM_CHAT_ENABLED",
    ):
        monkeypatch.delenv(k, raising=False)
    assert telegram_block_from_env() == {}


def test_telegram_block_from_env_token_and_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "123")
    monkeypatch.setenv("TELEGRAM_LLM_CHAT_ENABLED", "true")
    d = telegram_block_from_env()
    assert d["bot_token"] == "t"
    assert d["chat_id"] == "123"
    assert d["llm_chat_enabled"] is True


def test_telegram_notify_json(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TELEGRAM_NOTIFY_JSON", json.dumps({"alert_ws": False}))
    d = telegram_block_from_env()
    assert d["notify"]["alert_ws"] is False


def test_alerts_subdict_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TELEGRAM_ALERTS_ENABLED", "1")
    monkeypatch.setenv("TELEGRAM_ALERTS_WS_COOLDOWN_SEC", "120")
    d = alerts_subdict_from_env()
    assert d["enabled"] is True
    assert d["ws_cooldown_sec"] == 120.0
