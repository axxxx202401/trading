#!/usr/bin/env python3
"""
历史 K 线 + 与线上一致的多因子 ``MultiFactorScorer``（增强数据可为空）。

用于 ROADMAP P1「回测 / 走步」的最小雏形：统计信号分布，**非**资金曲线、**非**撮合成交。

用法（项目根、已配置 binance/config.yaml，建议主网密钥拉 K 线）::

    python3 examples/signal_scan.py --symbol ETHUSDT --interval 4h --days 60
    python3 examples/signal_scan.py --symbol BTCUSDT --interval 1h --days 14 --entry 3.0 --strong 5.0

输出：控制台摘要；可选 ``--csv data/backtest/signal_scan_ETHUSDT_4h.csv``
"""
from __future__ import annotations

import argparse
import csv
import logging
import sys
import time
from collections import Counter
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backtest.kline_fetch import fetch_klines_range
from binance.client import BinanceClient
from binance.config import BinanceConfig
from indicators.trend import atr_ratio_percentile_rank
from strategy.scorer import MultiFactorScorer


def _parse_kline_row(row: list) -> tuple[float, float, float, float, float]:
    o, h, low, c, v = float(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[5])
    return o, h, low, c, v


def run_scan(
    *,
    symbol: str,
    interval: str,
    days: int,
    entry_threshold: float,
    strong_threshold: float,
    min_bars: int,
    csv_path: str | None,
) -> dict[str, object]:
    logging.getLogger("strategy.scorer").setLevel(logging.WARNING)

    cfg_path = _ROOT / "binance" / "config.yaml"
    cfg = BinanceConfig(config_file=str(cfg_path)) if cfg_path.is_file() else BinanceConfig()
    # 与 Web K 线一致：测试网时尽量用主网拉行情
    if cfg.testnet and getattr(cfg, "extra_data_from_mainnet", True):
        mk = getattr(cfg, "mainnet_api_key", "") or ""
        ms = getattr(cfg, "mainnet_secret_key", "") or ""
        if mk and ms:
            client = BinanceClient(
                cfg,
                rest_url=BinanceConfig.LIVE_REST_URL,
                api_key=mk,
                secret_key=ms,
            )
        else:
            client = BinanceClient(cfg)
    else:
        client = BinanceClient(cfg)

    end_ms = int(time.time() * 1000)
    start_ms = end_ms - int(days * 86400 * 1000)
    raw = fetch_klines_range(client, symbol.upper(), interval, start_ms, end_ms)
    if len(raw) < min_bars + 5:
        raise SystemExit(f"K 线不足: {len(raw)} 根，需要 > {min_bars}")

    scorer = MultiFactorScorer(
        entry_threshold=entry_threshold,
        strong_threshold=strong_threshold,
    )

    opens: list[float] = []
    highs: list[float] = []
    lows: list[float] = []
    closes: list[float] = []
    volumes: list[float] = []
    ts_ms: list[int] = []

    for row in raw:
        o, h, low, c, v = _parse_kline_row(row)
        ts_ms.append(int(row[0]))
        opens.append(o)
        highs.append(h)
        lows.append(low)
        closes.append(c)
        volumes.append(v)

    ctr: Counter[str] = Counter()
    rows_out: list[dict[str, object]] = []

    for i in range(min_bars, len(closes)):
        sl = slice(0, i + 1)
        sig = scorer.score(
            symbol=symbol.upper(),
            closes=closes[sl],
            highs=highs[sl],
            lows=lows[sl],
            volumes=volumes[sl],
        )
        name = sig.signal_type.value
        ctr[name] += 1
        rows_out.append(
            {
                "time_utc_ms": ts_ms[i],
                "close": closes[i],
                "score": round(sig.score, 4),
                "signal": name,
            }
        )

    summary = {
        "symbol": symbol.upper(),
        "interval": interval,
        "days_requested": days,
        "bars": len(closes),
        "scored_bars": len(rows_out),
        "entry_threshold": entry_threshold,
        "strong_threshold": strong_threshold,
        "distribution": dict(ctr),
    }

    atr_pctile: float | None = None
    atr_last_pct: float | None = None
    if len(closes) >= min_bars + 2:
        atr_pctile, atr_last_pct = atr_ratio_percentile_rank(highs, lows, closes, 14)
    summary["atr14_ratio_percentile_rank"] = atr_pctile
    summary["atr14_last_over_close_pct"] = atr_last_pct
    if len(closes) > min_bars and closes[min_bars] and closes[-1]:
        summary["buy_hold_return_from_first_scored_bar_pct"] = round(
            100.0 * (closes[-1] / closes[min_bars] - 1.0),
            4,
        )
    else:
        summary["buy_hold_return_from_first_scored_bar_pct"] = None

    if csv_path:
        p = Path(csv_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["time_utc_ms", "close", "score", "signal"])
            w.writeheader()
            for r in rows_out:
                w.writerow(r)
        summary["csv"] = str(p.resolve())

    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description="历史 K 线信号扫描（MultiFactorScorer）")
    ap.add_argument("--symbol", default="ETHUSDT", help="合约，如 ETHUSDT")
    ap.add_argument("--interval", default="4h", help="K 线周期 1h/4h/1d 等")
    ap.add_argument("--days", type=int, default=45, help="回溯自然日")
    ap.add_argument("--entry", type=float, default=3.0, dest="entry_threshold", help="entry_threshold")
    ap.add_argument("--strong", type=float, default=5.0, dest="strong_threshold", help="strong_threshold")
    ap.add_argument("--min-bars", type=int, default=100, help="从第几根 K 开始打分（与策略 min_data_size 类似）")
    ap.add_argument("--csv", default="", help="可选：写出 CSV 路径")
    args = ap.parse_args()
    csv_path = args.csv.strip() or None
    s = run_scan(
        symbol=args.symbol,
        interval=args.interval,
        days=max(1, args.days),
        entry_threshold=args.entry_threshold,
        strong_threshold=args.strong_threshold,
        min_bars=max(20, args.min_bars),
        csv_path=csv_path,
    )
    print("=== signal_scan 摘要 ===")
    for k, v in s.items():
        if k != "distribution":
            print(f"{k}: {v}")
    print("signal 分布:", s["distribution"])


if __name__ == "__main__":
    main()
