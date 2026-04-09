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
    """按小数位数向下取整；precision<=0 表示整数步（与 LOT_SIZE 步长为 1 时一致）。"""
    d = Decimal(str(value))
    if precision <= 0:
        return str(d.quantize(Decimal("1"), rounding=ROUND_DOWN))
    fmt = "0." + "0" * precision
    return str(d.quantize(Decimal(fmt), rounding=ROUND_DOWN))


def format_price(value: float, precision: int = 2) -> str:
    d = Decimal(str(value))
    fmt = "0." + "0" * precision
    return str(d.quantize(Decimal(fmt), rounding=ROUND_DOWN))


SYMBOL_PRECISION = {
    "BTCUSDT": {"price": 2, "qty": 3},
    "ETHUSDT": {"price": 2, "qty": 3},
    # SOLUSDT：数量须为整数 SOL（步长 1）；qty=0 → format_quantity 按整数向下取整。
    # 补仓「不足 1 抬到 1」仅对 INTEGER_CONTRACT_SYMBOLS 生效，见 engine/executor.add_to_position。
    "SOLUSDT": {"price": 2, "qty": 0},
}

# 数量必须为整数个合约单位的交易对（当前仅 SOLUSDT）；新增时务必同步 SYMBOL_PRECISION.qty。
INTEGER_CONTRACT_SYMBOLS: frozenset[str] = frozenset({"SOLUSDT"})


def requires_integer_contract_quantity(symbol: str) -> bool:
    """是否按整数数量下单（与币安 LOT_SIZE 一致；目前仅 SOL）。"""
    return str(symbol).upper() in INTEGER_CONTRACT_SYMBOLS


def get_precision(symbol: str) -> dict[str, int]:
    """获取交易对精度配置"""
    return SYMBOL_PRECISION.get(symbol, {"price": 2, "qty": 3})
