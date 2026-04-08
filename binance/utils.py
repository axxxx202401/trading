"""
币安 API 工具函数
签名、时间戳、参数格式化
"""
from __future__ import annotations

import hashlib
import hmac
import time
from decimal import ROUND_DOWN, Decimal
from urllib.parse import urlencode


def get_timestamp() -> int:
    """毫秒级 Unix 时间戳"""
    return int(time.time() * 1000)


def create_signature(query_string: str, secret_key: str) -> str:
    """
    HMAC SHA256 签名

    币安签名规则: HMAC-SHA256(query_string, secret_key)
    """
    return hmac.new(
        secret_key.encode("utf-8"),
        query_string.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def build_query_string(params: dict, secret_key: str) -> str:
    """
    构建带签名的查询字符串

    自动追加 timestamp 和 signature
    """
    params["timestamp"] = get_timestamp()
    query = urlencode(params)
    signature = create_signature(query, secret_key)
    return f"{query}&signature={signature}"


def format_quantity(value: float, precision: int = 3) -> str:
    d = Decimal(str(value))
    fmt = "0." + "0" * precision
    return str(d.quantize(Decimal(fmt), rounding=ROUND_DOWN))


def format_price(value: float, precision: int = 2) -> str:
    d = Decimal(str(value))
    fmt = "0." + "0" * precision
    return str(d.quantize(Decimal(fmt), rounding=ROUND_DOWN))


SYMBOL_PRECISION = {
    "BTCUSDT": {"price": 2, "qty": 3},
    "ETHUSDT": {"price": 2, "qty": 3},
    "SOLUSDT": {"price": 2, "qty": 0},
}


def get_precision(symbol: str) -> dict[str, int]:
    """获取交易对精度配置"""
    return SYMBOL_PRECISION.get(symbol, {"price": 2, "qty": 3})
