"""供 LLM 查询当前交易策略：与 main.py load_profiles 同源（PostgreSQL）。"""
from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any


def trading_strategy_snapshot_json(trading_root: Path) -> dict[str, Any]:
    """
    返回当前生效的合约级参数（与 load_profiles 同源），不含 API 密钥。
    """
    _ = trading_root
    try:
        from strategy.profile import load_profiles
    except Exception as e:
        return {"ok": False, "error": f"无法导入 strategy.profile: {e}"}

    try:
        profiles = load_profiles(account_balance=1_000_000.0)
    except Exception as e:
        return {"ok": False, "error": str(e)}

    try:
        from binance.config import BinanceConfig

        bc = BinanceConfig()
        testnet = bool(bc.testnet)
        dual = bool(getattr(bc, "dual_position_mode", False))
    except Exception:
        testnet, dual = True, False

    return {
        "ok": True,
        "source": "postgresql",
        "mode": "per_symbol",
        "exchange_flags": {
            "testnet": testnet,
            "dual_position_mode": dual,
        },
        "strategies_resolved": [asdict(p) for p in profiles],
        "note": "策略来自 strategy_templates 与 symbol_strategy_bindings；字段含义见 strategy/profile.py。",
    }
