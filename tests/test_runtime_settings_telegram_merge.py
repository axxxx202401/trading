"""runtime_settings_service：telegram 与 DB 深度合并。"""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest


def test_get_merged_config_telegram_notify_deep_merge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_raw(_session) -> dict:
        return {
            "telegram": {
                "notify": {
                    "algo_sl_tp": False,
                    "risk_alert": True,
                    "market_submit": False,
                    "generic": True,
                },
            },
        }

    monkeypatch.setattr(
        "web.services.runtime_settings_service.get_raw_db_config",
        fake_raw,
    )
    monkeypatch.setattr(
        "web.services.runtime_settings_service.telegram_block_from_env",
        lambda: {},
    )
    from web.services.runtime_settings_service import get_merged_config

    m = get_merged_config(MagicMock())
    tg = m["telegram"]
    n = tg["notify"]
    assert n["algo_sl_tp"] is False
    assert n["market_submit"] is False
    assert n["generic"] is True
    assert n["risk_alert"] is True
