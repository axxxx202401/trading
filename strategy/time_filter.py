"""时间段过滤器 — 根据亚/欧/美时段历史胜率动态调整入场门槛。"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from enum import Enum

logger = logging.getLogger(__name__)


class TradingSession(str, Enum):
    """交易时段划分（UTC 时间）。"""

    ASIA = "asia"           # UTC 00:00 - 08:00 (亚洲 08:00-16:00)
    EUROPE = "europe"       # UTC 07:00 - 15:00 (欧洲 08:00-16:00 CET)
    US = "us"               # UTC 13:00 - 21:00 (美东 08:00-16:00 EST)
    OVERLAP_EU_US = "eu_us" # UTC 13:00 - 15:00 (欧美重叠)
    OFF_HOURS = "off"       # UTC 21:00 - 00:00


def current_session(ts: datetime | None = None) -> TradingSession:
    """识别当前所处的交易时段。"""
    if ts is None:
        ts = datetime.now(timezone.utc)
    h = ts.hour

    if 13 <= h < 15:
        return TradingSession.OVERLAP_EU_US
    if 13 <= h < 21:
        return TradingSession.US
    if 7 <= h < 15:
        return TradingSession.EUROPE
    if 0 <= h < 8:
        return TradingSession.ASIA
    return TradingSession.OFF_HOURS


def compute_session_win_rates(
    trade_rows: list[dict],
    min_trades: int = 5,
) -> dict[str, dict]:
    """从 trade_journal_events 统计各时段胜率。

    返回 {session_name: {"wins": N, "losses": N, "win_rate": 0.xx, "trades": N}}
    """
    buckets: dict[str, dict] = {}

    for s in TradingSession:
        buckets[s.value] = {"wins": 0, "losses": 0, "trades": 0, "win_rate": None}

    for row in trade_rows:
        event = (row.get("event") or "").strip()
        if event not in ("CLOSE_FULL", "CLOSE_PARTIAL"):
            continue

        time_utc = row.get("time_utc")
        if isinstance(time_utc, str):
            try:
                time_utc = datetime.fromisoformat(time_utc)
            except (ValueError, TypeError):
                continue
        if not isinstance(time_utc, datetime):
            continue

        session = current_session(time_utc)
        pnl = float(row.get("pnl_usdt_est") or 0)
        b = buckets[session.value]
        b["trades"] += 1
        if pnl > 0:
            b["wins"] += 1
        elif pnl < 0:
            b["losses"] += 1

    for name, b in buckets.items():
        total = b["wins"] + b["losses"]
        if total >= min_trades:
            b["win_rate"] = b["wins"] / total

    return buckets


def session_threshold_adjustment(
    session_stats: dict[str, dict],
    current: TradingSession,
    base_threshold: float = 0.0,
    floor_win_rate: float = 0.35,
    bump_per_pct: float = 0.05,
) -> float:
    """根据当前时段的历史胜率计算入场门槛调整量。

    胜率低于 floor_win_rate 时按差值比例提高门槛；
    高于 50% 时略微降低门槛（鼓励在优势时段交易）。
    """
    stats = session_stats.get(current.value)
    if stats is None or stats.get("win_rate") is None:
        return base_threshold

    wr = stats["win_rate"]

    if wr < floor_win_rate:
        gap = floor_win_rate - wr
        bump = gap * 100 * bump_per_pct
        return base_threshold + min(bump, 2.0)

    if wr > 0.55:
        bonus = (wr - 0.55) * 100 * bump_per_pct * 0.3
        return base_threshold - min(bonus, 0.5)

    return base_threshold


class TimeFilter:
    """时间段过滤器 — 集成到 strategy_instance 中使用。"""

    def __init__(
        self,
        enabled: bool = True,
        min_trades_for_stats: int = 5,
        floor_win_rate: float = 0.35,
        bump_per_pct: float = 0.05,
    ):
        self.enabled = enabled
        self.min_trades = min_trades_for_stats
        self.floor_win_rate = floor_win_rate
        self.bump_per_pct = bump_per_pct
        self._session_stats: dict[str, dict] = {}
        self._last_refresh_ts: float = 0

    def update_stats(self, trade_rows: list[dict]) -> None:
        """刷新时段统计（由外部定期调用）。"""
        self._session_stats = compute_session_win_rates(trade_rows, self.min_trades)

    def get_threshold_adjustment(self) -> float:
        """返回当前时段的入场门槛调整量。"""
        if not self.enabled:
            return 0.0
        session = current_session()
        return session_threshold_adjustment(
            self._session_stats,
            session,
            base_threshold=0.0,
            floor_win_rate=self.floor_win_rate,
            bump_per_pct=self.bump_per_pct,
        )

    def current_session_info(self) -> dict:
        """返回当前时段信息（供日志/Telegram 使用）。"""
        session = current_session()
        stats = self._session_stats.get(session.value, {})
        adj = self.get_threshold_adjustment()
        return {
            "session": session.value,
            "win_rate": stats.get("win_rate"),
            "trades": stats.get("trades", 0),
            "threshold_adjustment": adj,
        }
