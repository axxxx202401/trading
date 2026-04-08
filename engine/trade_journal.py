"""
结构化交易流水：主存储为 PostgreSQL；CSV 仅可选备份。

权威对账仍以币安 GET /fapi/v1/income 等 API 为准；本库为机器人侧事件。
环境变量：TRADE_JOURNAL_WRITE_PG（默认 true）、TRADE_JOURNAL_WRITE_CSV（默认 false）。
详见 docs/TRADE_JOURNAL_DB.md。
"""
from __future__ import annotations

import csv
import logging
import os
import threading
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


def _env_on(key: str, default: bool) -> bool:
    v = os.environ.get(key)
    if v is None:
        return default
    return v.strip().lower() in ("1", "true", "yes", "on")


class TradeJournal:
    """线程安全：PostgreSQL 为主，可选 CSV 备份。"""

    _HEADER = (
        "time_utc",
        "strategy",
        "symbol",
        "side",
        "event",
        "qty",
        "pnl_usdt_est",
        "reason",
        "note",
    )

    def __init__(self, csv_path: str | None = None) -> None:
        """
        ``csv_path``：启用 CSV 备份时的文件路径；不传则仅在开启
        ``TRADE_JOURNAL_WRITE_CSV`` 时使用 ``data/trades_journal.csv``（相对 CWD）。
        """
        self.write_csv = _env_on("TRADE_JOURNAL_WRITE_CSV", False)
        self.write_pg = _env_on("TRADE_JOURNAL_WRITE_PG", True)
        if not self.write_csv and not self.write_pg:
            logger.warning(
                "TRADE_JOURNAL_WRITE_CSV 与 TRADE_JOURNAL_WRITE_PG 均为 false，"
                "流水将不落地；已强制开启 PG 写入",
            )
            self.write_pg = True

        if csv_path:
            self.csv_path = os.path.abspath(csv_path)
        else:
            self.csv_path = os.path.abspath(
                os.path.join(os.getcwd(), "data", "trades_journal.csv"),
            )

        self._lock = threading.Lock()
        if self.write_csv:
            self._ensure_file()

    @property
    def journal_uri(self) -> str:
        """供 Telegram / 上下文展示：主存储为 PG。"""
        if self.write_pg:
            return "postgresql:trading_web.trade_journal_events"
        return self.csv_path or ""

    def _ensure_file(self) -> None:
        d = os.path.dirname(self.csv_path)
        if d:
            os.makedirs(d, exist_ok=True)
        if not os.path.exists(self.csv_path):
            with open(self.csv_path, "w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow(self._HEADER)
            logger.info("已创建交易流水 CSV 备份: %s", self.csv_path)

    def append(
        self,
        strategy: str,
        symbol: str,
        side: str,
        event: str,
        qty: float,
        pnl_usdt_est: float | None,
        reason: str = "",
        note: str = "",
    ) -> None:
        """追加一行（pnl 为 None 时表示开仓等无已实现盈亏）"""
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        qty_s = f"{qty:.8f}".rstrip("0").rstrip(".")
        pnl_s = "" if pnl_usdt_est is None else f"{pnl_usdt_est:.6f}"
        reason_s = reason.replace("\n", " ")[:500]
        note_s = note.replace("\n", " ")[:500]
        row = [ts, strategy, symbol, side, event, qty_s, pnl_s, reason_s, note_s]
        with self._lock:
            if self.write_csv:
                with open(self.csv_path, "a", newline="", encoding="utf-8") as f:
                    csv.writer(f).writerow(row)
            if self.write_pg:
                try:
                    from engine.trade_journal_pg import try_insert_trade_journal_row

                    try_insert_trade_journal_row(
                        ts,
                        strategy,
                        symbol,
                        side,
                        event,
                        qty_s,
                        pnl_s or None,
                        reason_s,
                        note_s,
                    )
                except Exception as e:
                    logger.warning("PostgreSQL 流水写入异常: %s", e)
