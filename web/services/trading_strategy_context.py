"""供 LLM 查询当前交易策略：binance/config.yaml 与代码默认合并后的 TradingProfile。"""
from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any

import yaml


def trading_strategy_snapshot_json(trading_root: Path) -> dict[str, Any]:
    """
    返回当前生效的 swing/scalp 参数（与 main.py load_profiles 同源），不含 API 密钥。
    """
    path = trading_root / "binance" / "config.yaml"
    if not path.is_file():
        return {"ok": False, "error": f"未找到配置文件: {path}"}

    try:
        with open(path, encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
    except Exception as e:
        return {"ok": False, "error": str(e)}

    binance = cfg.get("binance") or {}
    if not isinstance(binance, dict):
        binance = {}

    try:
        from strategy.profile import load_profiles
    except Exception as e:
        return {"ok": False, "error": f"无法导入 strategy.profile: {e}"}

    try:
        profiles = load_profiles(str(path), account_balance=1_000_000.0)
    except Exception as e:
        return {"ok": False, "error": str(e)}

    ss = cfg.get("symbol_strategies")
    mode = "per_symbol" if isinstance(ss, dict) and len(ss) > 0 else "legacy"

    return {
        "ok": True,
        "config_path": str(path),
        "mode": mode,
        "symbols_config": cfg.get("symbols"),
        "symbol_strategies": ss,
        "symbol_overrides": cfg.get("symbol_overrides"),
        "exchange_flags": {
            "testnet": bool(binance.get("testnet", True)),
            "dual_position_mode": bool(binance.get("dual_position_mode", False)),
        },
        "strategies_resolved": [asdict(p) for p in profiles],
        "strategy_growth": cfg.get("strategy_growth"),
        "validation_run": cfg.get("validation_run"),
        "note": (
            "mode=per_symbol：顶层 symbol_strategies 为每个合约指定 swing 或 scalp，"
            "symbol_overrides 可按合约覆盖参数；bind_symbol 表示单币实例。"
            "mode=legacy：strategies.swing / strategies.scalp 各一条，沿用 strategies.*.symbols。"
            "字段含义见 strategy/profile.py。不含密钥。"
        ),
    }
