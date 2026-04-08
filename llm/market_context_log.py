"""
周期性记录「行情摘要 + 当前策略参数（含成长增量）」到 NDJSON，供离线分析与并入 LoRA 数据管线。

与 `learning_log.append_chat_sample`（chat 格式）分离：本文件每行一条 JSON 对象，**不是** mlx-lm 直接可用的 train 行；
合并训练前需经 `scripts/run_lora_pipeline.sh` 或自定义脚本转为 `messages` 格式。

配置：`binance/config.yaml` → `llm.market_context_log`（见 `llm/settings.get_market_context_log_config`）。
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

logger = logging.getLogger(__name__)


def append_market_context_line(abs_path: str, record: dict[str, Any]) -> None:
    line = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
    try:
        os.makedirs(os.path.dirname(abs_path) or ".", exist_ok=True)
        with open(abs_path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError as e:
        logger.warning("[行情策略快照] 写入失败 %s: %s", abs_path, e)


def build_market_strategy_context_record(bot: Any) -> dict[str, Any]:
    """
    从运行中的 MultiStrategyBot 采集可序列化快照（不写密钥）。
    """
    from strategy.strategy_growth import (
        get_deltas_for_strategies,
        get_symbol_deltas_for_strategies,
    )

    names = [inst.profile.name for inst in bot.strategies]
    deltas: dict[str, float] = {}
    sym_deltas: dict[str, dict[str, float]] = {}
    if getattr(bot, "growth_cfg", None) and bot.growth_cfg.enabled:
        try:
            deltas = get_deltas_for_strategies(bot.growth_cfg.state_path, names)
            sym_deltas = get_symbol_deltas_for_strategies(
                bot.growth_cfg.state_path, names
            )
        except Exception as e:
            logger.debug("[行情策略快照] 读取 growth deltas: %s", e)

    strategies_out: list[dict[str, Any]] = []
    for inst in bot.strategies:
        try:
            et = float(getattr(inst.scorer, "entry_threshold", 0.0))
            st = float(getattr(inst.scorer, "strong_threshold", 0.0))
        except (TypeError, ValueError):
            et, st = 0.0, 0.0
        sname = inst.profile.name
        strategies_out.append(
            {
                "name": sname,
                "symbols": list(inst.symbols),
                "main_interval": inst.profile.main_interval,
                "confirm_interval": inst.profile.confirm_interval,
                "scan_interval_sec": inst.profile.scan_interval,
                "entry_threshold": round(et, 4),
                "strong_threshold": round(st, 4),
                "growth_delta": round(float(deltas.get(sname, 0.0)), 6),
                "symbol_growth_deltas": {
                    k: round(float(v), 6)
                    for k, v in (sym_deltas.get(sname) or {}).items()
                },
            }
        )

    symbols_snap: list[dict[str, Any]] = []
    for sym in list(bot._all_symbols)[:32]:
        row: dict[str, Any] = {"symbol": sym}
        try:
            row["last_price"] = round(float(bot.data_feed.get_current_price(sym)), 8)
        except Exception as e:
            row["price_error"] = str(e)[:80]
        try:
            fr = bot.data_feed.get_funding_rate(sym)
            if fr is not None:
                row["funding_rate"] = round(float(fr), 8)
        except Exception:
            pass
        try:
            basis = bot.data_feed.get_basis_pct(sym)
            if basis is not None:
                row["basis_pct"] = round(float(basis), 6)
        except Exception:
            pass
        symbols_snap.append(row)

    fg: int | None = None
    try:
        fg = bot.data_feed.get_fear_greed_index()
    except Exception:
        pass

    growth_on = bool(getattr(bot, "growth_cfg", None) and bot.growth_cfg.enabled)
    adapt_on = bool(getattr(bot, "_db_adaptive_cfg", None) and bot._db_adaptive_cfg.enabled)

    return {
        "schema_version": 1,
        "kind": "market_strategy_context",
        "as_of_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "testnet": bool(bot.config.testnet),
        "strategy_growth_enabled": growth_on,
        "db_strategy_adaptive_enabled": adapt_on,
        "fear_greed_index": fg,
        "strategies": strategies_out,
        "symbols": symbols_snap,
    }


def _regime_tag_from_atr_percentile(pct: float | None) -> str:
    if pct is None:
        return "atr_unavailable"
    b = round(pct / 25.0) * 25
    b = max(0, min(100, b))
    return f"atr_pctile_{b}"


def build_strategy_growth_tick_record(bot: Any, summary: dict[str, Any]) -> dict[str, Any]:
    """
    策略成长本轮**确有门槛调整**时附加一行 NDJSON（kind=strategy_growth_tick），
    含基于主周期 K 线缓存的 ATR/close 分位（regime_tag），与 market_strategy_context 区分。
    """
    from indicators.trend import atr_ratio_percentile_rank

    pct: float | None = None
    last_atr_pct: float | None = None
    sym_used = ""
    iv_used = ""

    try:
        for inst in getattr(bot, "strategies", []):
            main_iv = getattr(inst.profile, "main_interval", None) or "4h"
            syms = getattr(inst, "symbols", None) or []
            for sym in syms:
                buf = bot.data_feed.get_buffer(sym, main_iv)
                if buf and buf.size >= 20:
                    pct, last_atr_pct = atr_ratio_percentile_rank(
                        buf.highs, buf.lows, buf.closes, 14
                    )
                    sym_used, iv_used = sym, main_iv
                    break
            if sym_used:
                break
    except Exception as e:
        logger.debug("[strategy_growth_tick] ATR 分位: %s", e)

    tag = _regime_tag_from_atr_percentile(pct)

    return {
        "schema_version": 1,
        "kind": "strategy_growth_tick",
        "as_of_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "testnet": bool(getattr(bot.config, "testnet", True)),
        "regime_tag": tag,
        "atr_percentile_rank": pct,
        "atr_last_over_close_pct": last_atr_pct,
        "atr_reference": {"symbol": sym_used, "interval": iv_used} if sym_used else None,
        "changes": list(summary.get("changes") or []),
        "symbol_changes": list(summary.get("symbol_changes") or []),
    }


def append_strategy_growth_tick_line(abs_path: str, bot: Any, summary: dict[str, Any]) -> None:
    """写入一行 kind=strategy_growth_tick（需与 append_market_context_line 相同 jsonl 路径）。"""
    rec = build_strategy_growth_tick_record(bot, summary)
    append_market_context_line(abs_path, rec)
