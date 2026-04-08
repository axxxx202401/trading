"""telegram_alerts 边沿与阈值逻辑（不发起真实 HTTP）。"""
from __future__ import annotations

from engine.telegram_alerts import (
    TelegramAlertsConfig,
    TelegramAlertState,
    load_telegram_alerts_config_merged,
    maybe_notify_daily_loss,
    notify_ws_edge,
    record_main_loop_exception,
)


class _FakeTg:
    def __init__(self) -> None:
        self.enabled = True
        self.sent: list[str] = []

    def send_alert_event(self, key: str, text: str) -> bool:
        return self.send(text)

    def send(self, text: str) -> bool:
        self.sent.append(text)
        return True


def test_load_telegram_alerts_config_merged() -> None:
    cfg = load_telegram_alerts_config_merged(
        {"alerts": {"enabled": True, "ws_disconnect": False, "ws_cooldown_sec": 60}},
    )
    assert cfg.enabled is True
    assert cfg.ws_disconnect is False
    assert cfg.ws_cooldown_sec == 60.0


def test_ws_disconnect_edge() -> None:
    tg = _FakeTg()
    cfg = TelegramAlertsConfig(enabled=True, ws_disconnect=True, ws_cooldown_sec=0)
    st = TelegramAlertState(prev_ws_ok=True)
    notify_ws_edge(tg, cfg, st, False)
    assert len(tg.sent) == 1
    assert "WebSocket" in tg.sent[0]
    notify_ws_edge(tg, cfg, st, True)
    assert len(tg.sent) == 2
    assert "恢复" in tg.sent[1]


def test_daily_loss_once_per_utc_day() -> None:
    tg = _FakeTg()
    cfg = TelegramAlertsConfig(enabled=True, daily_loss_threshold_usdt=10.0)
    st = TelegramAlertState()
    maybe_notify_daily_loss(tg, cfg, st, -15.0, "2026-03-31")
    assert len(tg.sent) == 1
    maybe_notify_daily_loss(tg, cfg, st, -20.0, "2026-03-31")
    assert len(tg.sent) == 1


def test_ws_respects_send_alert_false() -> None:
    """notify 关闭 alert_ws 时不应发出 WS 告警。"""
    from engine.telegram_notifier import TelegramNotifier

    calls: list[str] = []

    def fake_send(text: str) -> bool:
        calls.append(text)
        return True

    tg = TelegramNotifier(
        bot_token="t",
        chat_id="1",
        enabled=True,
        notify={"alert_ws": False},
    )
    tg.send = fake_send  # type: ignore[method-assign]
    cfg = TelegramAlertsConfig(enabled=True, ws_disconnect=True, ws_cooldown_sec=0)
    st = TelegramAlertState(prev_ws_ok=True)
    notify_ws_edge(tg, cfg, st, False)
    assert calls == []


def test_main_loop_error_burst() -> None:
    tg = _FakeTg()
    cfg = TelegramAlertsConfig(
        enabled=True,
        main_loop_errors_before_notify=3,
        main_loop_error_window_sec=10_000.0,
    )
    st = TelegramAlertState()
    for _ in range(2):
        record_main_loop_exception(tg, cfg, st)
    assert len(tg.sent) == 0
    record_main_loop_exception(tg, cfg, st)
    assert len(tg.sent) == 1
