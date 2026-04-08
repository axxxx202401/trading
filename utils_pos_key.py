"""双向持仓统一键 — 全局复用。

键格式: ``BTCUSDT:LONG`` / ``BTCUSDT:SHORT``；
单向持仓时退化为 ``BTCUSDT``。
"""
from __future__ import annotations


def pos_key(symbol: str, direction: str | None = None) -> str:
    """双向持仓时用 ``BTCUSDT:LONG`` 作为内部键，单向时仍用 ``BTCUSDT``。"""
    if direction and direction.upper() in ("LONG", "SHORT"):
        return f"{symbol}:{direction.upper()}"
    return symbol


def sym_from_key(key: str) -> str:
    """从 pos_key 中提取真实交易对名称。"""
    return key.split(":")[0]


def dir_from_key(key: str) -> str | None:
    """从 pos_key 中提取方向（无方向返回 None）。"""
    parts = key.split(":")
    return parts[1] if len(parts) > 1 else None
