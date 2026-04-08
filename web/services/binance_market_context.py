"""币安 U 本位合约行情摘要，供 LLM 工具调用（与图表同源 market_client，测试网时可用主网行情）。"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

_VALID_INTERVALS = frozenset(
    "1m 3m 5m 15m 30m 1h 2h 4h 6h 8h 12h 1d 3d 1w 1M".split()
)


def _utc_line(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def binance_futures_market_snapshot_text(
    trading_root: Path,
    symbol: str,
    *,
    interval: str = "4h",
    kline_limit: int = 48,
    kline_tail_rows: int = 16,
) -> str:
    """
    拉取 ticker24h、premiumIndex、openInterest、fundingRate、K 线尾部摘要。
    """
    from web.services import binance_service

    sym = (symbol or "ETHUSDT").strip().upper()
    if not sym.endswith("USDT"):
        sym = sym + "USDT"

    iv = (interval or "4h").strip()
    if iv not in _VALID_INTERVALS:
        iv = "4h"

    kline_limit = max(10, min(int(kline_limit or 48), 300))
    kline_tail_rows = max(5, min(int(kline_tail_rows or 16), 48))

    lines: list[str] = []
    client = binance_service.get_market_client(trading_root)
    cfg = client.config
    testnet = bool(getattr(cfg, "testnet", True))
    lines.append(f"交易对: {sym}")
    lines.append(f"行情源: {'测试网 testnet' if testnet else '主网 live'}（K 线等与前端图表同源 market_client）")
    lines.append("")

    # —— 24h ticker ——
    try:
        t24 = client.get_ticker_24h(sym)
        if isinstance(t24, dict):
            lines.append("【24h 行情】")
            for key in (
                "lastPrice",
                "priceChange",
                "priceChangePercent",
                "highPrice",
                "lowPrice",
                "volume",
                "quoteVolume",
                "openPrice",
            ):
                if key in t24:
                    lines.append(f"  {key}: {t24[key]}")
            lines.append("")
    except Exception as e:
        lines.append(f"【24h 行情】不可用: {e}\n")

    # —— 标记价 / 指数价 ——
    try:
        prem = client.get_premium_index(sym)
        if isinstance(prem, dict):
            lines.append("【标记价 / 指数价】")
            for key in ("markPrice", "indexPrice", "estimatedSettlePrice", "lastFundingRate"):
                if key in prem:
                    lines.append(f"  {key}: {prem[key]}")
            lines.append("")
    except Exception as e:
        lines.append(f"【标记价】不可用: {e}\n")

    # —— 持仓量 ——
    try:
        oi = client.get_open_interest(sym)
        if isinstance(oi, dict):
            lines.append("【持仓量 openInterest】")
            lines.append(f"  {json.dumps(oi, ensure_ascii=False)}")
            lines.append("")
    except Exception as e:
        lines.append(f"【持仓量】不可用: {e}\n")

    # —— 资金费率（最近几期）——
    try:
        frs = client.get_funding_rate(sym, limit=8)
        lines.append("【资金费率 fundingRate（最近若干期）】")
        if frs:
            for r in frs[-5:]:
                ft = r.get("fundingTime")
                rate = r.get("fundingRate")
                t_s = _utc_line(int(ft)) if ft else "?"
                lines.append(f"  {t_s}  rate={rate}")
        else:
            lines.append("  (无返回)")
        lines.append("")
    except Exception as e:
        lines.append(f"【资金费率】不可用: {e}\n")

    # —— K 线摘要 ——
    try:
        kl = client.get_klines(sym, interval=iv, limit=kline_limit)
        lines.append(f"【K 线】interval={iv} 共 {len(kl)} 根（展示最近 {kline_tail_rows} 根 OHLCV）")
        if kl:
            tail = kl[-kline_tail_rows:]
            highs: list[float] = []
            lows: list[float] = []
            closes: list[float] = []
            vols: list[float] = []
            for k in kl:
                highs.append(float(k[2]))
                lows.append(float(k[3]))
                closes.append(float(k[4]))
                vols.append(float(k[5]))
            lines.append(
                f"  窗口内: 最高价 {max(highs):.8g} 最低价 {min(lows):.8g} "
                f"最新收盘 {closes[-1]:.8g} 成交量合计(基础币) {sum(vols):.8g}"
            )
            for k in tail:
                t0 = int(k[0])
                o, h, low, c, v = float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[5])
                lines.append(
                    f"  {_utc_line(t0)}  O={o:.8g} H={h:.8g} L={low:.8g} C={c:.8g} V={v:.8g}"
                )
        lines.append("")
    except Exception as e:
        lines.append(f"【K 线】不可用: {e}\n")

    # —— 大户多空比（主网数据接口；测试网常为空）——
    try:
        lsr = client.get_long_short_ratio(sym, period="4h", limit=5)
        lines.append("【大户多空比 topLongShortPositionRatio（可能仅主网有数据）】")
        if lsr:
            lines.append(f"  {json.dumps(lsr[-3:], ensure_ascii=False)}")
        else:
            lines.append("  (空 — 测试网或无权限时常见)")
        lines.append("")
    except Exception as e:
        lines.append(f"【大户多空比】不可用: {e}\n")

    lines.append(f"快照生成 UTC: {datetime.now(timezone.utc).isoformat()}")
    return "\n".join(lines)
