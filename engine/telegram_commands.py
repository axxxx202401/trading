"""
Telegram 指令：getUpdates 长轮询，仅响应配置中的 chat_id（只读查询，不下单）。

模型对话：telegram.llm_chat_enabled 为 true 时，普通文字直接送大模型（与 Web 助手同源 tools）；
若以 /help、/持仓、帮助、账户 等识别为指令则只执行指令。仍支持 /chat、/问、/ai 前缀（等价于普通提问）。
"""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import IO, Any

logger = logging.getLogger(__name__)

# 跨进程互斥：同一主机上仅允许一个进程对同一 Bot 做 getUpdates（避免 main.py 与 Web 内嵌机器人双开抢轮询）
_poll_lock_fp: IO[str] | None = None


def acquire_telegram_poll_lock(project_root: str) -> bool:
    """
    使用 flock 独占锁文件 data/telegram_getupdates_poll.lock。
    若另一进程已持有锁，返回 False。本进程已成功持有时再次调用返回 True。
    """
    global _poll_lock_fp
    if _poll_lock_fp is not None:
        return True
    try:
        import fcntl
    except ImportError:
        logger.warning(
            "当前环境无 fcntl，无法跨进程互斥 Telegram 轮询；请勿同时运行多份交易进程。",
        )
        return True
    root = (project_root or "").strip()
    if not root:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(root, "data", "telegram_getupdates_poll.lock")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    f = open(path, "a+", encoding="utf-8")
    try:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        f.close()
        return False
    except OSError as e:
        logger.warning("获取 Telegram 轮询锁失败: %s", e)
        try:
            f.close()
        except OSError:
            pass
        return False
    _poll_lock_fp = f
    logger.info("已独占 Telegram getUpdates 轮询锁: %s", path)
    return True


def release_telegram_poll_lock() -> None:
    """释放 acquire_telegram_poll_lock 取得的锁（进程内可重复调用）。"""
    global _poll_lock_fp
    if _poll_lock_fp is None:
        return
    try:
        import fcntl

        fcntl.flock(_poll_lock_fp.fileno(), fcntl.LOCK_UN)
    except Exception:
        pass
    try:
        _poll_lock_fp.close()
    except Exception:
        pass
    _poll_lock_fp = None
    logger.debug("已释放 Telegram getUpdates 轮询锁")


def _offset_file_path(context: dict[str, Any], chat_id: str) -> str:
    root = str(context.get("project_root") or "").strip()
    if not root:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    data_dir = os.path.join(root, "data")
    os.makedirs(data_dir, exist_ok=True)
    safe_chat = "".join(ch for ch in str(chat_id) if ch.isdigit() or ch in ("-", "_")) or "default"
    return os.path.join(data_dir, f"telegram_getupdates_offset_{safe_chat}.txt")


def _load_offset(path: str) -> int:
    try:
        with open(path, encoding="utf-8") as f:
            raw = (f.read() or "").strip()
        if not raw:
            return 0
        v = int(raw)
        return v if v > 0 else 0
    except Exception:
        return 0


def _save_offset(path: str, offset: int) -> None:
    if int(offset) <= 0:
        return
    tmp = f"{path}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(str(int(offset)))
        os.replace(tmp, path)
    except Exception as e:
        logger.debug("保存 Telegram offset 失败: %s", e)


def _bootstrap_latest_offset(base: str, offset_path: str) -> int:
    """
    首次无本地 offset 时，跳到 Telegram 最新 update 之后，避免历史命令回放。
    """
    import requests

    try:
        r = requests.get(
            f"{base}/getUpdates",
            params={"offset": -1, "limit": 1, "timeout": 0, "allowed_updates": ["message"]},
            timeout=10,
        )
        if r.status_code != 200:
            return 0
        data = r.json()
        if not data.get("ok"):
            return 0
        arr = data.get("result") or []
        if not arr:
            return 0
        v = int(arr[-1].get("update_id", 0)) + 1
        if v > 0:
            _save_offset(offset_path, v)
            return v
    except Exception as e:
        logger.debug("初始化 Telegram offset 失败: %s", e)
    return 0


def _safe_float(x: Any, default: float = 0.0) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def _extract_llm_chat_body(text: str) -> str | None:
    """若为 /chat /问 /ai 开头，返回正文；否则 None。无正文时返回空串。"""
    t = (text or "").strip()
    if not t:
        return None
    parts = t.split(maxsplit=1)
    cmd0 = parts[0]
    if "@" in cmd0:
        cmd0 = cmd0.split("@", 1)[0]
    key = cmd0.lower()
    if key in ("/chat", "/问", "/ai"):
        return parts[1].strip() if len(parts) > 1 else ""
    return None


def _normalize_cmd(text: str) -> str:
    if not text:
        return ""
    t = text.strip()
    if not t:
        return ""
    first = t.split()[0]
    if first.startswith("/"):
        if "@" in first:
            first = first.split("@", 1)[0]
        return first.lower()
    # 无斜杠关键词
    aliases = {
        "帮助": "/help",
        "help": "/help",
        "账户": "/account",
        "持仓": "/positions",
        "盈亏": "/pnl",
        "状态": "/status",
    }
    key = t.split()[0]
    return aliases.get(key, "")


def _format_account(client: Any) -> str:
    try:
        acc = client.get_account()
    except Exception as e:
        return f"【账户】拉取失败: {e}"
    tw = _safe_float(acc.get("totalWalletBalance"))
    tu = _safe_float(acc.get("totalUnrealizedProfit"))
    tm = _safe_float(acc.get("totalMarginBalance"))
    av = _safe_float(acc.get("availableBalance"))
    mw = _safe_float(acc.get("maxWithdrawAmount"))
    lines = [
        "【账户】U 本位合约",
        f"钱包余额: {tw:.4f} USDT",
        f"未实现盈亏: {tu:.4f} USDT",
        f"保证金余额: {tm:.4f} USDT",
        f"可用: {av:.4f} USDT",
        f"最大可转出: {mw:.4f} USDT",
    ]
    try:
        bal = client.get_balance()
        usdt = next((b for b in bal if b.get("asset") == "USDT"), None)
        if usdt:
            lines.append(
                f"USDT 钱包余额: {_safe_float(usdt.get('balance')):.4f} | "
                f"可用 {_safe_float(usdt.get('availableBalance')):.4f} | "
                f"未实现 {_safe_float(usdt.get('crossUnPnl')):.4f}"
            )
    except Exception:
        pass
    return "\n".join(lines)


def _format_positions(client: Any) -> str:
    try:
        rows = client.get_positions()
    except Exception as e:
        return f"【持仓】拉取失败: {e}"
    if not rows:
        return "【持仓】当前无仓"
    lines: list[str] = ["【持仓】"]
    for p in rows:
        sym = p.get("symbol", "")
        amt = _safe_float(p.get("positionAmt"))
        side = p.get("positionSide", "BOTH")
        entry = _safe_float(p.get("entryPrice"))
        upnl = _safe_float(p.get("unRealizedProfit"))
        lev = p.get("leverage", "")
        lines.append(
            f"{sym} {side} amt={amt:.6g} 均价={entry:.6g} "
            f"未实现={upnl:.4f}U 杠杆={lev}x"
        )
    return "\n".join(lines)


def _format_pnl(client: Any) -> str:
    from engine.account_reporter import (
        fetch_period_net_income_usdt,
        fetch_rolling_net_income_usdt,
        format_window_line,
        utc_day_bounds_ms,
    )

    try:
        start_ms, end_ms = utc_day_bounds_ms()
        today = fetch_period_net_income_usdt(client, start_ms, end_ms)
        w24 = fetch_rolling_net_income_usdt(client, 24)
        w7 = fetch_rolling_net_income_usdt(client, 24 * 7)
        w30 = fetch_rolling_net_income_usdt(client, 24 * 30)
    except Exception as e:
        return f"【盈亏】汇总失败: {e}"
    return (
        "【盈亏】费后（已实现+手续费+资金费）\n"
        + format_window_line("今日(UTC)", today)
        + "\n"
        + format_window_line("24小时", w24)
        + "\n"
        + format_window_line("7天", w7)
        + "\n"
        + format_window_line("30天", w30)
    )


def _tail_journal(path: str, n: int = 10) -> str:
    n = max(1, min(n, 50))
    if (path or "").strip().lower().startswith("postgresql:"):
        try:
            from engine.trade_journal_pg import fetch_journal_tail_text

            return fetch_journal_tail_text(n)
        except Exception as e:
            return f"(读取 PG 流水失败: {e})"
    if not path or not os.path.isfile(path):
        return "(无本地 CSV 备份文件；主存为 PostgreSQL，请配置 DATABASE_URL 并查看上栏)"
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.readlines()
        if len(lines) <= 1:
            return "(暂无流水记录)"
        data = lines[1:]
        tail = data[-n:] if len(data) > n else data
        return "".join(tail).strip()
    except Exception as e:
        return f"(读取流水失败: {e})"


def _format_status(ctx: dict[str, Any]) -> str:
    testnet = ctx.get("testnet", True)
    names: list[str] = ctx.get("strategy_names") or []
    get_occ = ctx.get("get_occupied")
    occ = {}
    if callable(get_occ):
        try:
            occ = get_occ() or {}
        except Exception as e:
            occ = {"(error)": str(e)}
    jp = ctx.get("journal_path", "")
    tail = _tail_journal(jp, 10)
    lines = [
        "【状态】",
        f"环境: {'测试网' if testnet else '正式网'}",
        f"策略: {', '.join(names) if names else '(无)'}",
        f"协调占用: {occ if occ else '(无)'}",
        "— 最近流水(最多10行，主存 PostgreSQL) —",
        tail[:3500],
    ]
    return "\n".join(lines)


def _help_text() -> str:
    return (
        "【指令】只读查询，不下单\n"
        "/help /start — 帮助\n"
        "/account 或 /账户 — 合约账户摘要\n"
        "/positions 或 /持仓 — 非零持仓\n"
        "/pnl 或 /盈亏 — 今日(UTC)+24h/7d/30d 费后盈亏\n"
        "/status 或 /状态 — 运行环境、策略、占用、最近流水\n"
        "其他任意文字 — 模型对话（须 telegram.llm_chat_enabled: true）\n"
        "关键词（无斜杠）: 帮助 账户 持仓 盈亏 状态；也可 /chat、/问、/ai 加问题（可选）"
    )


def _run_telegram_llm(user_text: str, ctx: dict[str, Any], notifier: Any) -> None:
    root = str(ctx.get("project_root") or "").strip()
    if not root:
        notifier.send("内部错误：缺少 project_root")
        return

    stop_typing = threading.Event()

    def _typing_pump() -> None:
        while not stop_typing.is_set():
            notifier.send_chat_action("typing")
            if stop_typing.wait(4.0):
                break

    typing_thread = threading.Thread(target=_typing_pump, daemon=True, name="telegram-llm-typing")
    typing_thread.start()
    try:
        from llm.telegram_assistant import run_telegram_assistant

        reply = run_telegram_assistant(user_text, root)
        notifier.send_long(reply)
    except Exception as e:
        logger.exception("Telegram 模型对话失败")
        notifier.send_long(f"对话失败: {e}"[:4000])
    finally:
        stop_typing.set()
        typing_thread.join(timeout=2.0)


def _dispatch(
    cmd: str,
    client: Any,
    notifier: Any,
    ctx: dict[str, Any],
) -> None:
    cmd = (cmd or "").strip().lower()
    if cmd in ("/help", "/start", "help"):
        notifier.send_long(_help_text())
        return
    if cmd in ("/account", "/账户"):
        notifier.send_long(_format_account(client))
        return
    if cmd in ("/positions", "/持仓"):
        notifier.send_long(_format_positions(client))
        return
    if cmd in ("/pnl", "/盈亏"):
        notifier.send_long(_format_pnl(client))
        return
    if cmd in ("/status", "/状态"):
        notifier.send_long(_format_status(ctx))
        return
    notifier.send_long(f"未知指令: {cmd}\n{_help_text()}")


def telegram_command_loop(
    bot_token: str,
    chat_id: str,
    client: Any,
    notifier: Any,
    stop_event: threading.Event,
    context: dict[str, Any],
) -> None:
    """
    阻塞循环：getUpdates 长轮询，直到 stop_event 置位。
    仅处理来自 chat_id 的消息。
    """
    import requests

    base = f"https://api.telegram.org/bot{bot_token}"
    want = str(chat_id).strip()
    offset_path = _offset_file_path(context, want)
    offset = _load_offset(offset_path)
    if offset <= 0:
        boot = _bootstrap_latest_offset(base, offset_path)
        if boot > 0:
            offset = boot
    logger.info("Telegram 指令线程已运行，仅响应 chat_id=%s", want)

    # 409：同一 token 只能有一个 getUpdates 长轮询；多进程会互踢，节流日志避免刷屏
    last_409_log = 0.0
    last_other_err_log = 0.0

    while not stop_event.is_set():
        try:
            r = requests.get(
                f"{base}/getUpdates",
                params={"offset": offset, "timeout": 25, "allowed_updates": ["message"]},
                timeout=35,
            )
            if r.status_code == 409:
                now = time.monotonic()
                if now - last_409_log >= 120.0:
                    last_409_log = now
                    logger.warning(
                        "Telegram getUpdates HTTP 409（Conflict）：同一 Bot 只能有一个长轮询。"
                        "请勿同时跑多份交易进程（例如重复启动控制台或第二套机器人），"
                        "或只在一处保留 telegram.commands_enabled: true。"
                    )
                time.sleep(25)
                continue
            if r.status_code != 200:
                now = time.monotonic()
                if now - last_other_err_log >= 60.0:
                    last_other_err_log = now
                    logger.warning(
                        "Telegram getUpdates HTTP %s: %s",
                        r.status_code,
                        (r.text or "")[:300],
                    )
                time.sleep(5)
                continue
            data = r.json()
            if not data.get("ok"):
                now = time.monotonic()
                if now - last_other_err_log >= 60.0:
                    last_other_err_log = now
                    logger.warning("Telegram getUpdates: %s", data)
                time.sleep(5)
                continue
            for u in data.get("result") or []:
                offset = int(u["update_id"]) + 1
                _save_offset(offset_path, offset)
                if stop_event.is_set():
                    break
                msg = u.get("message") or {}
                cid = msg.get("chat", {}).get("id")
                if cid is None or str(cid) != want:
                    continue
                text = (msg.get("text") or "").strip()
                if not text:
                    continue

                # 可选前缀 /chat、/问、/ai：去掉前缀后与普通提问一致
                chat_body = _extract_llm_chat_body(text)
                if chat_body is not None:
                    if not getattr(notifier, "llm_chat_enabled", False):
                        notifier.send_long(
                            "模型对话未启用。请在 web/.env 设置 TELEGRAM_LLM_CHAT_ENABLED=true，"
                            "或在 binance/config.yaml 的 telegram 下设置 llm_chat_enabled: true"
                            "（需 oMLX 与 DATABASE_URL 等依赖）"
                        )
                        continue
                    if not str(chat_body).strip():
                        notifier.send_long(
                            "已开启模型对话时，直接发送问题即可；也可加前缀 /chat、/问、/ai"
                        )
                        continue
                    _run_telegram_llm(str(chat_body).strip(), context, notifier)
                    continue

                ncmd = _normalize_cmd(text)
                if ncmd:
                    try:
                        notifier.send_chat_action("typing")
                        _dispatch(ncmd, client, notifier, context)
                    except Exception as e:
                        logger.warning("Telegram 指令处理异常: %s", e)
                        try:
                            notifier.send(f"指令执行失败: {e}"[:500])
                        except Exception:
                            pass
                    continue

                if getattr(notifier, "llm_chat_enabled", False):
                    _run_telegram_llm(text, context, notifier)
                continue
        except requests.exceptions.RequestException as e:
            logger.debug("Telegram getUpdates 网络异常: %s", e)
            time.sleep(5)
        except Exception as e:
            logger.warning("Telegram 指令循环异常: %s", e)
            time.sleep(5)

    logger.info("Telegram 指令线程已退出")
