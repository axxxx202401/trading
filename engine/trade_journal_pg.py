"""
交易流水直接写入 PostgreSQL（与 Web 控制台共用 trading_web.trade_journal_events）。
机器人进程需能 import web（项目根在 PYTHONPATH），且配置 DATABASE_URL（见 web/.env）。
"""
from __future__ import annotations

import logging
import os
from datetime import date, datetime, timedelta, timezone
from typing import Any

logger = logging.getLogger(__name__)


def _parse_ts(s: str) -> datetime:
    s = (s or "").strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)


def try_insert_trade_journal_row(
    time_utc_iso: str,
    strategy: str,
    symbol: str,
    side: str,
    event: str,
    qty_str: str,
    pnl_usdt_est: str | None,
    reason: str,
    note: str,
) -> bool:
    """
    插入一行；与 CSV 同步逻辑共用 source_hash 去重。
    失败时打日志并返回 False（不阻塞交易主流程）。
    """
    if os.environ.get("TRADE_JOURNAL_WRITE_PG", "true").strip().lower() not in (
        "1",
        "true",
        "yes",
        "on",
    ):
        return False
    try:
        from sqlalchemy import select

        from engine.journal_hash import trade_journal_row_hash
        from strategy.trade_reviewer import persist_review, review_trade
        from web.database import SessionLocal
        from web.models import TradeJournalEvent
    except Exception as e:
        logger.debug("PG 流水依赖未就绪，跳过: %s", e)
        return False

    pnl_for_hash = (pnl_usdt_est or "").strip()
    h = trade_journal_row_hash(
        time_utc_iso,
        strategy,
        symbol,
        side,
        event,
        qty_str,
        pnl_for_hash,
        reason,
    )
    sess = SessionLocal()
    try:
        if sess.execute(
            select(TradeJournalEvent.id).where(TradeJournalEvent.source_hash == h)
        ).scalar():
            return True
        t = _parse_ts(time_utc_iso)
        pnl = pnl_for_hash or None
        ev = TradeJournalEvent(
            time_utc=t,
            strategy=(strategy or "").strip() or "?",
            symbol=(symbol or "").strip() or "?",
            side=(side or "").strip() or "?",
            event=(event or "").strip() or "?",
            qty=(qty_str or "").strip() or "0",
            pnl_usdt_est=pnl,
            reason=(reason or "").strip(),
            note=(note or "").strip(),
            source_hash=h,
        )
        sess.add(ev)
        sess.commit()

        # 平仓事件写入复盘表（trade_reviews）用于胜率/回撤统计
        try:
            review = review_trade(
                {
                    "id": ev.id,
                    "time_utc": ev.time_utc,
                    "strategy": ev.strategy,
                    "symbol": ev.symbol,
                    "side": ev.side,
                    "event": ev.event,
                    "qty": ev.qty,
                    "pnl_usdt_est": ev.pnl_usdt_est,
                    "reason": ev.reason,
                    "note": ev.note,
                },
            )
            if review is not None:
                persist_review(review)
        except Exception:
            logger.debug("写入 trade_reviews 失败（不影响主流程）", exc_info=True)
        return True
    except Exception as e:
        sess.rollback()
        logger.warning("写入 PostgreSQL 交易流水失败: %s", e)
        return False
    finally:
        sess.close()


def _event_to_row_dict(ev: Any) -> dict[str, Any]:
    """与 CSV DictReader 行结构一致，供 strategy_growth / 统计脚本复用。"""
    ts = ev.time_utc
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    else:
        ts = ts.astimezone(timezone.utc)
    iso = ts.strftime("%Y-%m-%dT%H:%M:%SZ")
    pnl = ev.pnl_usdt_est
    if pnl is None:
        pnl_s = ""
    else:
        pnl_s = str(pnl).strip()
    return {
        "time_utc": iso,
        "strategy": (ev.strategy or "").strip(),
        "symbol": (ev.symbol or "").strip(),
        "side": (ev.side or "").strip(),
        "event": (ev.event or "").strip(),
        "qty": (ev.qty or "").strip(),
        "pnl_usdt_est": pnl_s,
        "reason": (ev.reason or "").strip(),
        "note": (ev.note or "").strip(),
    }


def fetch_journal_rows_for_analytics(recent_days: float) -> list[dict[str, Any]]:
    """
    从 PG 读取流水行（与 CSV 列兼容）。
    ``recent_days > 0`` 时只取 ``time_utc >= now - recent_days``；``<= 0`` 表示全表（数据量大时注意）。
    """
    try:
        from sqlalchemy import select

        from web.database import SessionLocal
        from web.models import TradeJournalEvent
    except Exception as e:
        logger.warning("PG 流水查询依赖未就绪: %s", e)
        return []

    sess = SessionLocal()
    try:
        q = select(TradeJournalEvent).order_by(TradeJournalEvent.time_utc)
        if recent_days > 0:
            cutoff = datetime.now(timezone.utc) - timedelta(days=recent_days)
            q = q.where(TradeJournalEvent.time_utc >= cutoff)
        evs = sess.execute(q).scalars().all()
        return [_event_to_row_dict(ev) for ev in evs]
    except Exception as e:
        logger.warning("查询 trade_journal_events 失败: %s", e)
        return []
    finally:
        sess.close()


def fetch_journal_tail_text(n: int = 10) -> str:
    """
    最近 n 条流水（按时间升序），格式与 CSV 数据行相近，供 Telegram /status 等展示。
    主存为 PostgreSQL 时使用本函数；失败时返回可读错误说明字符串。
    """
    n = max(1, min(int(n), 50))
    try:
        from sqlalchemy import desc, select

        from web.database import SessionLocal
        from web.models import TradeJournalEvent
    except Exception as e:
        return f"(PG 流水不可用: {e})"

    sess = SessionLocal()
    try:
        q = (
            select(TradeJournalEvent)
            .order_by(desc(TradeJournalEvent.time_utc))
            .limit(n)
        )
        evs = list(sess.execute(q).scalars().all())
        evs.reverse()
        if not evs:
            return "(暂无流水记录)"
        lines: list[str] = []
        for ev in evs:
            d = _event_to_row_dict(ev)
            row = ",".join(
                [
                    d["time_utc"],
                    d["strategy"],
                    d["symbol"],
                    d["side"],
                    d["event"],
                    d["qty"],
                    d["pnl_usdt_est"],
                    d["reason"],
                    d["note"],
                ]
            )
            lines.append(row)
        return "\n".join(lines)
    except Exception as e:
        return f"(读取 PG 流水失败: {e})"
    finally:
        sess.close()


def fetch_close_rows_for_utc_date(day_utc: date) -> list[dict[str, Any]]:
    """某一 UTC 日内的平仓行（CLOSE_FULL / CLOSE_PARTIAL），供日终复盘等使用。"""
    try:
        from sqlalchemy import select

        from web.database import SessionLocal
        from web.models import TradeJournalEvent
    except Exception as e:
        logger.warning("PG 流水查询依赖未就绪: %s", e)
        return []

    start = datetime(
        day_utc.year, day_utc.month, day_utc.day, tzinfo=timezone.utc
    )
    end = start + timedelta(days=1)
    sess = SessionLocal()
    try:
        q = (
            select(TradeJournalEvent)
            .where(
                TradeJournalEvent.time_utc >= start,
                TradeJournalEvent.time_utc < end,
                TradeJournalEvent.event.in_(["CLOSE_FULL", "CLOSE_PARTIAL"]),
            )
            .order_by(TradeJournalEvent.time_utc)
        )
        evs = sess.execute(q).scalars().all()
        return [_event_to_row_dict(ev) for ev in evs]
    except Exception as e:
        logger.warning("按日查询平仓流水失败: %s", e)
        return []
    finally:
        sess.close()
