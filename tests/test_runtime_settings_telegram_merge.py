"""runtime_settings_service：telegram 与 YAML 深度合并。"""
from __future__ import annotations

from pathlib import Path

import pytest


def test_get_merged_config_telegram_notify_deep_merge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    yaml_path = tmp_path / "config.yaml"
    yaml_path.write_text(
        """
telegram:
  enabled: true
  bot_token: "x"
  chat_id: "1"
  notify:
    algo_sl_tp: true
    market_submit: false
    generic: true
""",
        encoding="utf-8",
    )

    def fake_raw(_session) -> dict:
        return {
            "telegram": {
                "notify": {
                    "algo_sl_tp": False,
                    "risk_alert": True,
                },
            },
        }

    monkeypatch.setattr(
        "web.services.runtime_settings_service.get_raw_db_config",
        fake_raw,
    )
    from web.services.runtime_settings_service import get_merged_config

    m = get_merged_config(None, str(yaml_path))
    tg = m["telegram"]
    n = tg["notify"]
    assert n["algo_sl_tp"] is False
    assert n["market_submit"] is False
    assert n["generic"] is True
    assert n["risk_alert"] is True
