"""从币安 FAPI 拉取连续 K 线（分页）。"""
from __future__ import annotations

from typing import Any


def fetch_klines_range(
    client: Any,
    symbol: str,
    interval: str,
    start_ms: int,
    end_ms: int,
    *,
    limit_per_req: int = 1000,
) -> list[list]:
    """
    升序合并 K 线；``client.get_klines`` 须支持 start_time / end_time（与 ``binance.client.BinanceClient`` 一致）。
    """
    out: list[list] = []
    cur = start_ms
    while cur < end_ms:
        batch = client.get_klines(
            symbol=symbol,
            interval=interval,
            limit=min(limit_per_req, 1500),
            start_time=cur,
            end_time=end_ms,
        )
        if not batch:
            break
        out.extend(batch)
        last_open = int(batch[-1][0])
        nxt = last_open + 1
        if nxt <= cur:
            break
        cur = nxt
        if len(batch) < limit_per_req:
            break
    # 去重（按 open_time）
    seen: set[int] = set()
    merged: list[list] = []
    for row in out:
        t = int(row[0])
        if t in seen:
            continue
        seen.add(t)
        merged.append(row)
    merged.sort(key=lambda r: int(r[0]))
    return merged
