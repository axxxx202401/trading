"""
可选运维告警：Telegram 推送（与成交通知共用 bot，独立开关）。

配置：``binance/config.yaml`` → ``telegram.alerts``；``TELEGRAM_ALERTS_*`` 环境变量覆盖 YAML（见 ``config/telegram_env.py``）。
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

from config.telegram_env import alerts_subdict_from_env

logger = logging.getLogger(__name__)


@dataclass
class TelegramAlertsConfig:
    enabled: bool = False
    ws_disconnect: bool = True
    ws_cooldown_sec: float = 300.0
    daily_loss_threshold_usdt: float | None = None
    main_loop_errors_before_notify: int = 5
    main_loop_error_window_sec: float = 600.0


@dataclass
class TelegramAlertState:
    prev_ws_ok: bool = True
    last_ws_alert_ts: float = 0.0
    daily_loss_alert_utc_date: str | None = None
    main_loop_error_times: list[float] = field(default_factory=list)


def _alerts_config_from_raw(raw: dict[str, Any]) -> TelegramAlertsConfig:
    return TelegramAlertsConfig(
        enabled=bool(raw.get("enabled", False)),
        ws_disconnect=bool(raw.get("ws_disconnect", True)),
        ws_cooldown_sec=float(raw.get("ws_cooldown_sec", 300)),
        daily_loss_threshold_usdt=_opt_float(raw.get("daily_loss_threshold_usdt")),
        main_loop_errors_before_notify=max(
            1, int(raw.get("main_loop_errors_before_notify", 5))
        ),
        main_loop_error_window_sec=float(raw.get("main_loop_error_window_sec", 600)),
    )


def load_telegram_alerts_config(
    config_yaml_path: str,
    alerts_override: dict[str, Any] | None = None,
) -> TelegramAlertsConfig:
    """
    从 ``config.yaml`` 的 ``telegram.alerts`` 读取；环境变量 ``TELEGRAM_ALERTS_*`` 覆盖 YAML；
    若提供 ``alerts_override``（如 PG 合并结果）再浅层覆盖。
    """
    import os

    import yaml

    base_raw: dict[str, Any] = {}
    if config_yaml_path and os.path.isfile(config_yaml_path):
        try:
            with open(config_yaml_path, encoding="utf-8") as f:
                root = yaml.safe_load(f) or {}
            tg = root.get("telegram") or {}
            r = tg.get("alerts")
            if isinstance(r, dict):
                base_raw = dict(r)
        except Exception as e:
            logger.debug("读取 telegram.alerts 失败: %s", e)
    env_alerts = alerts_subdict_from_env()
    if env_alerts:
        base_raw = {**base_raw, **env_alerts}
    if isinstance(alerts_override, dict) and alerts_override:
        base_raw = {**base_raw, **alerts_override}
    if not base_raw:
        return TelegramAlertsConfig()
    return _alerts_config_from_raw(base_raw)


def load_telegram_alerts_config_merged(merged_telegram: dict | None) -> TelegramAlertsConfig:
    """
    从 ``get_merged_config()`` 得到的 ``telegram`` 子树读取 ``alerts``
    （已含 YAML、DB 与 **环境变量** 合并结果）；再叠一层 ``TELEGRAM_ALERTS_*`` 以便单独调用时一致。
    """
    if not isinstance(merged_telegram, dict):
        raw: dict[str, Any] = {}
    else:
        r = merged_telegram.get("alerts")
        raw = dict(r) if isinstance(r, dict) else {}
    env_alerts = alerts_subdict_from_env()
    if env_alerts:
        raw = {**raw, **env_alerts}
    if not raw:
        return TelegramAlertsConfig()
    return _alerts_config_from_raw(raw)


def _send_alert(telegram: Any, event_key: str, text: str) -> bool:
    """优先 ``send_alert_event``（受 notify 开关约束），否则回退 ``send``。"""
    if telegram is None or not getattr(telegram, "enabled", False):
        return False
    fn = getattr(telegram, "send_alert_event", None)
    if callable(fn):
        try:
            return bool(fn(event_key, text))
        except Exception as e:
            logger.debug("send_alert_event: %s", e)
            return False
    send = getattr(telegram, "send", None)
    if callable(send):
        return bool(send(text))
    return False


def _opt_float(v: Any) -> float | None:
    if v is None or v == "":
        return None
    try:
        x = float(v)
        return x if x > 0 else None
    except (TypeError, ValueError):
        return None


def notify_ws_edge(
    telegram: Any,
    cfg: TelegramAlertsConfig,
    state: TelegramAlertState,
    ws_ok_now: bool,
) -> None:
    """主循环末尾调用：根据上一轮结束时的连通性 ``state.prev_ws_ok`` 与当前 ``ws_ok_now`` 发边沿告警。"""
    if not cfg.enabled or not telegram or not getattr(telegram, "enabled", False):
        state.prev_ws_ok = ws_ok_now
        return
    if not cfg.ws_disconnect:
        state.prev_ws_ok = ws_ok_now
        return

    now = time.time()
    if state.prev_ws_ok and not ws_ok_now:
        if now - state.last_ws_alert_ts >= cfg.ws_cooldown_sec:
            text = "【运维告警】行情 WebSocket 当前不可用（程序将尝试重连）。"
            if _send_alert(telegram, "alert_ws", text):
                state.last_ws_alert_ts = now
                logger.warning("[Telegram告警] 已推送 WS 断开")
    elif not state.prev_ws_ok and ws_ok_now:
        if now - state.last_ws_alert_ts >= cfg.ws_cooldown_sec:
            text = "【运维告警】行情 WebSocket 已恢复连接。"
            if _send_alert(telegram, "alert_ws", text):
                state.last_ws_alert_ts = now
                logger.info("[Telegram告警] 已推送 WS 恢复")

    state.prev_ws_ok = ws_ok_now


def maybe_notify_daily_loss(
    telegram: Any,
    cfg: TelegramAlertsConfig,
    state: TelegramAlertState,
    today_net_usdt: float | None,
    utc_date_str: str,
) -> None:
    """今日(UTC)费后净额为负且绝对值达到阈值时，每个 UTC 日最多一条。"""
    if not cfg.enabled or not telegram or not getattr(telegram, "enabled", False):
        return
    th = cfg.daily_loss_threshold_usdt
    if th is None or today_net_usdt is None:
        return
    if today_net_usdt > -th:
        return
    if state.daily_loss_alert_utc_date == utc_date_str:
        return
    text = (
        f"【运维告警】今日(UTC)合约费后净额 {today_net_usdt:.4f} USDT，"
        f"已达到配置的亏损通知阈值（≥ {th:.4f} USDT）。"
    )
    if _send_alert(telegram, "alert_daily_loss", text):
        state.daily_loss_alert_utc_date = utc_date_str
        logger.warning("[Telegram告警] 已推送日亏阈值")


def record_main_loop_exception(
    telegram: Any,
    cfg: TelegramAlertsConfig,
    state: TelegramAlertState,
) -> None:
    if not cfg.enabled or not telegram or not getattr(telegram, "enabled", False):
        return
    n_req = cfg.main_loop_errors_before_notify
    win = cfg.main_loop_error_window_sec
    if n_req <= 0 or win <= 0:
        return
    now = time.time()
    state.main_loop_error_times.append(now)
    cutoff = now - win
    state.main_loop_error_times = [t for t in state.main_loop_error_times if t >= cutoff]
    if len(state.main_loop_error_times) < n_req:
        return
    text = (
        f"【运维告警】主循环 {len(state.main_loop_error_times)} 次异常（最近 {int(win)}s 内），"
        "请检查 trading.log / fapi_trace。"
    )
    if _send_alert(telegram, "alert_main_loop", text):
        state.main_loop_error_times.clear()
        logger.error("[Telegram告警] 已推送主循环异常堆积")
