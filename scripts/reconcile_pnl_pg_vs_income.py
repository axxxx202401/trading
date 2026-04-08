#!/usr/bin/env python3
"""
对比同一 UTC 时间窗口内：
- 币安 U 本位 ``GET /fapi/v1/income`` 汇总（REALIZED_PNL + COMMISSION + FUNDING_FEE），与
- PostgreSQL ``trade_journal_events`` 平仓行的 ``pnl_usdt_est`` 合计。

二者口径不同：PG 多为程序估算已实现盈亏；income 为交易所费后流水。本脚本用于发现**数量级异常**或漏记。

用法（项目根，需 binance/config.yaml 与 web/.env 中 DATABASE_URL）::

  python3 scripts/reconcile_pnl_pg_vs_income.py
  python3 scripts/reconcile_pnl_pg_vs_income.py --days 30

详见 docs/TRADE_JOURNAL_DB.md、docs/PROJECT_IMPROVEMENT_PLAN.md（P0-1）。
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime, timedelta, timezone

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


def main() -> int:
    from sqlalchemy import select

    from binance.client import BinanceClient
    from binance.config import BinanceConfig
    from engine.account_reporter import fetch_period_net_income_usdt
    from web.database import SessionLocal
    from web.models import TradeJournalEvent
    from web.services.stats_service import _parse_pnl

    ap = argparse.ArgumentParser(description="PG 平仓盈亏合计 vs 币安 income 区间净额")
    ap.add_argument("--days", type=int, default=7, help="回溯天数（UTC）")
    ap.add_argument(
        "--max-abs-diff",
        type=float,
        default=None,
        metavar="USDT",
        help="可选：若 |income_net - pg_sum| 超过该值则退出码 2（用于 cron/告警）",
    )
    args = ap.parse_args()
    days = max(1, min(int(args.days), 365))

    end = datetime.now(timezone.utc)
    start = end - timedelta(days=days)
    start_ms = int(start.timestamp() * 1000)
    end_ms = int(end.timestamp() * 1000)

    cfg_path = os.path.join(_ROOT, "binance", "config.yaml")
    cfg = BinanceConfig(config_file=cfg_path) if os.path.isfile(cfg_path) else BinanceConfig()
    client = BinanceClient(cfg)
    inc = fetch_period_net_income_usdt(client, start_ms, end_ms)

    sess = SessionLocal()
    try:
        rows = list(
            sess.execute(
                select(TradeJournalEvent).where(
                    TradeJournalEvent.time_utc >= start,
                    TradeJournalEvent.time_utc <= end,
                    TradeJournalEvent.event.in_(["CLOSE_FULL", "CLOSE_PARTIAL"]),
                )
            ).scalars().all()
        )
        pg_sum = sum(_parse_pnl(r.pnl_usdt_est) for r in rows)
    finally:
        sess.close()

    diff = inc["net"] - pg_sum
    abs_diff = abs(diff)
    print("--- 对账（估算 vs 交易所流水）---")
    print(f"区间 UTC: {start.isoformat()} → {end.isoformat()}  (最近 {days} 天)")
    print(f"测试网: {getattr(cfg, 'testnet', True)}")
    print()
    print(f"income 净额 (REALIZED+COMMISSION+FUNDING): {inc['net']:.6f} USDT")
    print(f"  REALIZED_PNL: {inc['realized_pnl']:.6f}  COMMISSION: {inc['commission']:.6f}  FUNDING: {inc['funding_fee']:.6f}")
    print(f"PG 平仓 pnl_usdt_est 合计: {pg_sum:.6f} USDT  (平仓事件数 {len(rows)})")
    print(f"差额 (income_net - pg_sum): {diff:.6f} USDT")
    max_ad = args.max_abs_diff
    if max_ad is not None and max_ad >= 0 and abs_diff > float(max_ad):
        print()
        print(
            f"阈值告警: |差额|={abs_diff:.6f} > --max-abs-diff={float(max_ad):.6f} USDT → 退出码 2",
        )
        return 2
    print()
    print("说明: 不一致常见于估算口径、部分平仓、或 income 含转账等；以交易所对账为准。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
