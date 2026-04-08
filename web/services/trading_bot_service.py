"""内嵌交易机器人：后台线程运行 engine.MultiStrategyBot，与 FastAPI 同进程。"""
from __future__ import annotations

import logging
import threading
from typing import Any

from sqlalchemy.orm import Session

from web.models import SyncState
from web.settings import get_settings

logger = logging.getLogger("web.trading_bot")

# trading_web.sync_state：用户上次在 Web 选择的「期望运行」；未设置时进程启动是否拉机器人由 TRADING_BOT_AUTOSTART 决定
_DESIRED_RUNNING_KEY = "trading_bot_desired_running"


def get_desired_running_state(db: Session) -> bool | None:
    """None=从未在 Web 保存过；True/False=上次点击启动/停止。"""
    row = db.get(SyncState, _DESIRED_RUNNING_KEY)
    if row is None:
        return None
    v = (row.value or "").strip().lower()
    if v in ("true", "1", "yes", "on"):
        return True
    if v in ("false", "0", "no", "off"):
        return False
    return None


def set_desired_running(db: Session, running: bool) -> None:
    row = db.get(SyncState, _DESIRED_RUNNING_KEY)
    val = "true" if running else "false"
    if row is None:
        db.add(SyncState(key=_DESIRED_RUNNING_KEY, value=val))
    else:
        row.value = val
    db.commit()


def _has_enabled_bindings(db: Session) -> bool:
    """数据库中是否存在至少一条启用的策略绑定。"""
    from web.models import SymbolStrategyBinding

    row = (
        db.query(SymbolStrategyBinding.id)
        .filter(SymbolStrategyBinding.enabled.is_(True))
        .first()
    )
    return row is not None


def should_launch_embedded_bot(db: Session) -> bool:
    """
    进程启动时是否自动拉起内嵌机器人。

    优先级：
    1. 若用户上次在 Web 面板**手动停止**了机器人（desired_running=false），
       但数据库中仍有启用的策略绑定 → **自动拉起**（合约配置页的「启用」是权威）。
    2. 若用户手动停止且无启用绑定 → 不拉。
    3. 从未保存偏好 → 只要有启用的策略绑定就自动拉起。
    4. 最终兜底 → TRADING_BOT_AUTOSTART 环境变量。
    """
    has_bindings = _has_enabled_bindings(db)

    if has_bindings:
        logger.info("检测到已启用的策略绑定，自动拉起交易机器人")
        return True

    desired = get_desired_running_state(db)
    if desired is not None:
        return desired

    return get_settings().trading_bot_autostart

_bot_lock = threading.RLock()
_bot_thread: threading.Thread | None = None
_bot_instance: Any = None  # MultiStrategyBot | None


def _config_file() -> str:
    return str(get_settings().trading_root / "binance" / "config.yaml")


def _run_embedded() -> None:
    global _bot_instance, _bot_thread
    try:
        from engine.bot_runtime import load_bot_runtime
        from engine.multi_strategy_bot import MultiStrategyBot

        config, profiles = load_bot_runtime(_config_file())
        if not profiles:
            logger.info("没有启用的策略绑定，内嵌机器人保持停止")
            return
        bot = MultiStrategyBot(config, profiles)
        with _bot_lock:
            _bot_instance = bot
        bot.start(embedded=True)
    except Exception:
        logger.exception("内嵌交易机器人异常退出")
    finally:
        with _bot_lock:
            _bot_instance = None
            _bot_thread = None


def is_running() -> bool:
    with _bot_lock:
        return _bot_thread is not None and _bot_thread.is_alive()


def get_status() -> dict[str, Any]:
    with _bot_lock:
        alive = _bot_thread is not None and _bot_thread.is_alive()
        has_bot = _bot_instance is not None
    return {
        "running": alive and has_bot,
        "starting": alive and not has_bot,
        "thread_alive": alive,
    }


def start_bot() -> dict[str, Any]:
    global _bot_thread
    with _bot_lock:
        if _bot_thread is not None and _bot_thread.is_alive():
            return {"ok": False, "error": "already_running", **get_status()}
        th = threading.Thread(target=_run_embedded, name="embedded-trading-bot", daemon=True)
        _bot_thread = th
        th.start()
    return {"ok": True, **get_status()}


def restart_bot() -> dict[str, Any]:
    """
    先停止再启动内嵌机器人线程，使下次启动重新执行 load_bot_runtime（含从 DB/YAML 读策略）。
    与 Web 同进程时无需重启整个 uvicorn；单独跑 python main.py 时仍需重启该进程。
    """
    s = stop_bot()
    if s.get("ok") is False and s.get("error") not in ("not_running",):
        return {"ok": False, "error": "stop_failed", "stop": s, **get_status()}
    return start_bot()


def stop_bot() -> dict[str, Any]:
    global _bot_thread
    with _bot_lock:
        b = _bot_instance
        th = _bot_thread
    if b is None and (th is None or not th.is_alive()):
        return {"ok": False, "error": "not_running", **get_status()}
    if b is not None:
        try:
            b.stop()
        except Exception as e:
            logger.warning("stop() 异常: %s", e)
    if th is not None and th.is_alive() and th is not threading.current_thread():
        th.join(timeout=120)
    return {"ok": True, **get_status()}
