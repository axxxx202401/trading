from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from web.deps import require_token
from web.services import binance_service
from web.settings import get_settings

router = APIRouter(prefix="/klines", tags=["klines"])


@router.get("")
def get_klines(
    _: str = Depends(require_token),
    symbol: str = Query("BTCUSDT"),
    interval: str = Query("1h"),
    limit: int = Query(300, ge=10, le=1500),
):
    s = get_settings()
    raw = binance_service.get_klines_for_chart(s.trading_root, symbol, interval, limit)
    # [[open_time, open, high, low, close, volume, ...], ...]
    out = []
    for row in raw:
        if len(row) >= 6:
            out.append(
                {
                    "time": int(row[0]),
                    "open": float(row[1]),
                    "high": float(row[2]),
                    "low": float(row[3]),
                    "close": float(row[4]),
                    "volume": float(row[5]),
                }
            )
    return {"symbol": symbol, "interval": interval, "candles": out}
