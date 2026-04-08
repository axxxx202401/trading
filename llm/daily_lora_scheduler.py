"""
在交易主程序进程内，按本地时间每天执行一次 daily_lora_update.sh（合并→LoRA→fuse→热重载 oMLX）。

注意：机器人需持续运行；若进程退出则当日不会触发。常关机的环境请改用 launchd（见 scripts/com.trading.daily-lora.plist.example）。
"""

from __future__ import annotations

import logging
import os
import subprocess
import threading
import time
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

_scheduler_started = False


def _seconds_until_local(hour: int, minute: int) -> float:
    now = datetime.now()
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return (target - now).total_seconds()


def _run_loop(project_root: str, script_path: str, hour: int, minute: int, force: bool) -> None:
    log_path = os.path.join(project_root, "data", "lora", "daily_lora_update.log")
    while True:
        wait = _seconds_until_local(hour, minute)
        logger.info(
            "[daily_lora] 约 %.0f 秒后执行（本地 %02d:%02d），日志见 %s",
            wait,
            hour,
            minute,
            log_path,
        )
        time.sleep(wait)
        logger.info("[daily_lora] 开始执行 %s", script_path)
        env = os.environ.copy()
        if force:
            env["DAILY_LORA_FORCE"] = "1"
        try:
            r = subprocess.run(
                ["/bin/bash", script_path],
                env=env,
                cwd=os.path.dirname(script_path),
            )
            logger.info(
                "[daily_lora] 结束 退出码=%s（详情见 data/lora/daily_lora_update.log）",
                r.returncode,
            )
        except Exception:
            logger.exception("[daily_lora] subprocess 异常")


def try_start_daily_lora_background(project_root: str) -> None:
    """若 config 中 llm.daily_autoupdate.enabled，启动 daemon 线程。"""
    global _scheduler_started
    if _scheduler_started:
        return
    from llm.settings import get_daily_autoupdate_settings

    cfg: dict | None = get_daily_autoupdate_settings()
    if not cfg:
        return
    script = os.path.join(project_root, "scripts", "daily_lora_update.sh")
    if not os.path.isfile(script):
        logger.warning("[daily_lora] 找不到脚本: %s", script)
        return
    _scheduler_started = True
    t = threading.Thread(
        target=_run_loop,
        args=(project_root, script, cfg["hour"], cfg["minute"], cfg["force"]),
        name="daily_lora_scheduler",
        daemon=True,
    )
    t.start()
    logger.info(
        "[daily_lora] 已启用全自动：每天本地 %02d:%02d 合并样本并尝试训练/更新模型",
        cfg["hour"],
        cfg["minute"],
    )
