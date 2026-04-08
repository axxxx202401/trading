"""
Telegram 成交通知（Bot API sendMessage）

配置优先读环境变量，缺省再读 binance/config.yaml 中 ``telegram`` 段（运行时合并见 ``config/telegram_env.py``）：

- ``TELEGRAM_BOT_TOKEN`` / ``TELEGRAM_CHAT_ID``
- ``TELEGRAM_ENABLED`` / ``TELEGRAM_COMMANDS_ENABLED`` / ``TELEGRAM_LLM_CHAT_ENABLED``
- ``TELEGRAM_NOTIFY_JSON``：JSON 对象，等价 ``telegram.notify`` 事件开关

可选 ``telegram.notify``：按事件类型开关（未列出的类型默认开启）。
可选 ``telegram.llm_chat_enabled``（YAML）或 ``TELEGRAM_LLM_CHAT_ENABLED``：非指令文字送模型对话；指令优先。
可选 `telegram.llm_chat_freeform`：已废弃（保留字段兼容旧配置，不再读取）。
可选 `llm.telegram_digest_enabled`：对通知追加一行本地 oMLX 摘要（见 llm/telegram_digest.py）。
"""
from __future__ import annotations

import logging
import os
from typing import Any

import yaml

logger = logging.getLogger(__name__)


class TelegramNotifier:
    """enabled=False 或未配置时所有 send 为空操作"""

    def __init__(
        self,
        bot_token: str = "",
        chat_id: str = "",
        enabled: bool = False,
        commands_enabled: bool = False,
        notify: dict[str, Any] | None = None,
        llm_chat_enabled: bool = False,
        llm_chat_freeform: bool = False,
    ):
        self.bot_token = (bot_token or "").strip()
        self.chat_id = str(chat_id or "").strip()
        self.enabled = bool(enabled) and bool(self.bot_token) and bool(self.chat_id)
        self.commands_enabled = bool(commands_enabled)
        self.llm_chat_enabled = bool(llm_chat_enabled)
        self.llm_chat_freeform = bool(llm_chat_freeform)
        self.notify: dict[str, bool] = {}
        if notify:
            for k, v in notify.items():
                self.notify[str(k)] = bool(v)

        if enabled and not self.enabled:
            logger.warning(
                "Telegram 已启用但缺少 bot_token 或 chat_id，通知将关闭",
            )
        elif self.enabled:
            logger.info("Telegram 成交通知已启用")

    def set_notify(self, notify: dict[str, Any] | None) -> None:
        """运行时覆盖 notify（如 PostgreSQL 与 YAML 合并结果）；主循环约 30s 刷新一次。"""
        self.notify = {}
        if notify:
            for k, v in notify.items():
                self.notify[str(k)] = bool(v)

    def should_notify(self, key: str) -> bool:
        """
        未在 notify 中显式配置时：多数事件默认开启；
        易刷屏项（市价 API 回显、平仓前撤单）默认关闭，可在 yaml 里设为 true。

        与 SL/TP 相关：`algo_sl_tp`、`sl_tp_adjust`、`sl_tp_ensure`、`risk_alert` 等；运维告警：
        `alert_ws`、`alert_daily_loss`、`alert_main_loop`（见 ``send_alert_event``）。
        """
        k = (key or "generic").strip() or "generic"
        if k in self.notify:
            return bool(self.notify[k])
        if k in ("market_submit", "cancel_orders", "limit_fill_detail"):
            return False
        return True

    def send(self, text: str) -> bool:
        if not self.enabled:
            return False
        text = (text or "").strip()
        if not text:
            return False
        try:
            import requests

            url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
            r = requests.post(
                url,
                json={
                    "chat_id": self.chat_id,
                    "text": text[:4096],
                    "disable_web_page_preview": True,
                },
                timeout=15,
            )
            if r.status_code != 200:
                logger.warning("Telegram 发送失败 HTTP %s: %s", r.status_code, r.text[:200])
                return False
            data = r.json()
            if not data.get("ok"):
                logger.warning("Telegram API: %s", data)
                return False
            return True
        except Exception as e:
            logger.warning("Telegram 发送异常: %s", e)
            return False

    def send_chat_action(self, action: str = "typing") -> bool:
        """
        聊天状态（输入中）：见 https://core.telegram.org/bots/api#sendchataction
        长耗时回复前可调用；typing 约 5 秒过期，长任务需周期性重发。
        """
        if not self.enabled:
            return False
        try:
            import requests

            url = f"https://api.telegram.org/bot{self.bot_token}/sendChatAction"
            r = requests.post(
                url,
                json={"chat_id": self.chat_id, "action": action},
                timeout=10,
            )
            if r.status_code != 200:
                return False
            data = r.json()
            return bool(data.get("ok"))
        except Exception as e:
            logger.debug("Telegram sendChatAction: %s", e)
            return False

    def send_alert_event(self, key: str, text: str) -> bool:
        """
        运维类告警（WS/日亏/主循环等），与 ``send_trade_event`` 共用 ``notify`` 开关。
        """
        if not self.should_notify(key):
            return False
        body = (text or "").strip()
        if not body:
            return False
        return self.send(body)

    def send_trade_event(self, key: str, text: str) -> bool:
        """
        按事件类型发送交易相关通知；可选追加 LLM 摘要（见 llm.telegram_digest_enabled）。
        """
        if not self.should_notify(key):
            return False
        body = (text or "").strip()
        if not body:
            return False
        try:
            from llm.telegram_digest import enrich_telegram_message

            final = enrich_telegram_message(body, event_key=key)
        except Exception:
            final = body
        return self.send(final)

    def send_long(self, text: str, chunk_size: int = 4000) -> bool:
        """超长文本分多条发送（单条上限约 4096，默认按 4000 切分）。"""
        text = (text or "").strip()
        if not text:
            return False
        if len(text) <= chunk_size:
            return self.send(text)
        ok = True
        for i in range(0, len(text), chunk_size):
            ok = self.send(text[i : i + chunk_size]) and ok
        return ok


def load_telegram_notifier(config_path: str | None = None) -> TelegramNotifier:
    """从 config.yaml 与环境变量加载。"""
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    env_en = os.getenv("TELEGRAM_ENABLED", "").lower() in ("1", "true", "yes")
    cmd_en = os.getenv("TELEGRAM_COMMANDS_ENABLED", "").lower() in ("1", "true", "yes")
    notify: dict[str, Any] = {}
    llm_chat = False
    llm_free = False

    _llm_raw = os.getenv("TELEGRAM_LLM_CHAT_ENABLED")
    if _llm_raw is not None and str(_llm_raw).strip() != "":
        llm_chat = str(_llm_raw).strip().lower() in ("1", "true", "yes", "on")

    if config_path and os.path.isfile(config_path):
        try:
            with open(config_path, encoding="utf-8") as f:
                cfg = yaml.safe_load(f) or {}
            tg = cfg.get("telegram", {})
            token = token or str(tg.get("bot_token", "") or "").strip()
            chat = chat or str(tg.get("chat_id", "") or "").strip()
            env_en = env_en or bool(tg.get("enabled", False))
            cmd_en = cmd_en or bool(tg.get("commands_enabled", False))
            raw_notify = tg.get("notify")
            if isinstance(raw_notify, dict):
                notify = dict(raw_notify)
            if _llm_raw is None or str(_llm_raw).strip() == "":
                llm_chat = bool(tg.get("llm_chat_enabled", False))
            llm_free = bool(tg.get("llm_chat_freeform", False))
        except Exception as e:
            logger.debug("读取 Telegram 配置失败: %s", e)

    return TelegramNotifier(
        bot_token=token,
        chat_id=chat,
        enabled=env_en,
        commands_enabled=cmd_en,
        notify=notify or None,
        llm_chat_enabled=llm_chat,
        llm_chat_freeform=llm_free,
    )
