"""
从币安合约 income 接口汇总盈亏（费后），供日志与 Telegram 汇报。

口径：REALIZED_PNL + COMMISSION + FUNDING_FEE；长区间按类型分页拉取（每类最多多页 1000 条）。
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from engine.telegram_notifier import TelegramNotifier

logger = logging.getLogger(__name__)


def _paginate_income_type(
    client: Any,
    income_type: str,
    start_ms: int,
    end_ms: int,
) -> list[dict]:
    """同一 incomeType 在时间区间内分页拉全（避免 30 天超过 1000 条）。"""
    rows: list[dict] = []
    cursor = start_ms
    for _ in range(200):
        try:
            chunk = client.get_income_history(
                income_type=income_type,
                start_time=cursor,
                end_time=end_ms,
                limit=1000,
            )
        except Exception as e:
            logger.debug("income 分页 %s: %s", income_type, e)
            break
        if not chunk:
            break
        rows.extend(chunk)
        last_t = int(chunk[-1].get("time", cursor))
        if last_t <= cursor:
            break
        if len(chunk) < 1000:
            break
        cursor = last_t + 1
        if cursor >= end_ms:
            break
    return rows


def fetch_period_net_income_usdt(
    client: Any,
    start_ms: int,
    end_ms: int,
) -> dict[str, float]:
    """
    汇总区间内 REALIZED_PNL + COMMISSION + FUNDING_FEE（与钱包变动一致口径）。
    """
    realized = commission = funding = 0.0
    n_r = n_c = n_f = 0.0

    for itype, target in [
        ("REALIZED_PNL", "r"),
        ("COMMISSION", "c"),
        ("FUNDING_FEE", "f"),
    ]:
        rows = _paginate_income_type(client, itype, start_ms, end_ms)
        s = sum(float(r.get("income", 0) or 0) for r in rows)
        if target == "r":
            realized, n_r = s, float(len(rows))
        elif target == "c":
            commission, n_c = s, float(len(rows))
        else:
            funding, n_f = s, float(len(rows))

    net = realized + commission + funding
    return {
        "realized_pnl": realized,
        "commission": commission,
        "funding_fee": funding,
        "net": net,
        "count_r": n_r,
        "count_c": n_c,
        "count_f": n_f,
    }


def fetch_rolling_net_income_usdt(client: Any, hours: float) -> dict[str, float]:
    """滚动窗口：从当前时刻往前 hours 小时。"""
    end_ms = int(time.time() * 1000)
    start_ms = int((time.time() - hours * 3600.0) * 1000)
    return fetch_period_net_income_usdt(client, start_ms, end_ms)


def utc_day_bounds_ms(now: datetime | None = None) -> tuple[int, int]:
    """当前 UTC 日的 [start_ms, end_ms]"""
    now = now or datetime.now(timezone.utc)
    sod = now.replace(hour=0, minute=0, second=0, microsecond=0)
    start_ms = int(sod.timestamp() * 1000)
    end_ms = int(now.timestamp() * 1000)
    return start_ms, end_ms


def log_today_pnl_summary(client: Any, tag: str = "账户") -> float | None:
    """拉取并打日志，返回费后净值（失败返回 None）"""
    try:
        start_ms, end_ms = utc_day_bounds_ms()
        d = fetch_period_net_income_usdt(client, start_ms, end_ms)
        net = d["net"]
        logger.info(
            "%s 今日(UTC)费后汇总: 净=%.4fU | 已实现=%.4f 手续费=%.4f 资金费=%.4f | 条数 r/c/f=%.0f/%.0f/%.0f",
            tag,
            net,
            d["realized_pnl"],
            d["commission"],
            d["funding_fee"],
            d["count_r"],
            d["count_c"],
            d["count_f"],
        )
        if net < 0:
            logger.warning(
                "%s 今日(UTC)费后为负 %.4fU，注意换手与阈值",
                tag, net,
            )
        return net
    except Exception as e:
        logger.debug("%s 费后汇总失败: %s", tag, e)
        return None


def format_window_line(label: str, d: dict[str, float]) -> str:
    return (
        f"{label}: 费后净 {d['net']:.4f} U | "
        f"已实现 {d['realized_pnl']:.4f} | 手续费 {d['commission']:.4f} | "
        f"资金费 {d['funding_fee']:.4f}"
    )


def log_hourly_pnl_report(
    client: Any,
    telegram: TelegramNotifier | None = None,
    tag: str = "[盈亏汇报]",
) -> None:
    """
    滚动窗口：近 24 小时 / 7 天 / 30 天（自当前时刻向前）。
    写日志；若 Telegram 已启用则推送一条汇总。
    """
    try:
        w24 = fetch_rolling_net_income_usdt(client, 24)
        w7 = fetch_rolling_net_income_usdt(client, 24 * 7)
        w30 = fetch_rolling_net_income_usdt(client, 24 * 30)

        logger.info("%s 滚动窗口费后盈亏（UTC 时刻起算向前推）", tag)
        logger.info("  %s", format_window_line("24小时", w24))
        logger.info("  %s", format_window_line("7天", w7))
        logger.info("  %s", format_window_line("30天", w30))

        body = (
            "【盈亏汇报】滚动窗口 费后净额\n"
            + format_window_line("24小时", w24)
            + "\n"
            + format_window_line("7天", w7)
            + "\n"
            + format_window_line("30天", w30)
        )
        if telegram is not None and getattr(telegram, "enabled", False):
            telegram.send(body)
    except Exception as e:
        logger.warning("%s 失败: %s", tag, e)
