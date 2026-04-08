"""
交易运行时配置：PostgreSQL 单行 JSON + 与 binance/config.yaml 深度合并（DB 覆盖文件）。
供机器人主循环、自适应、热重载、Web 管理页、LLM 工具共用。
"""
from __future__ import annotations

import copy
import logging
from typing import Any

from sqlalchemy.exc import ProgrammingError
from sqlalchemy.orm import Session

from config.telegram_env import telegram_block_from_env
from web.models import TradingRuntimeSettings

logger = logging.getLogger(__name__)

SETTINGS_KEY = "default"


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def _load_yaml_adaptive_block(yaml_path: str) -> dict[str, Any]:
    try:
        import yaml
        with open(yaml_path, encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
        raw = cfg.get("db_strategy_adaptive")
        return dict(raw) if isinstance(raw, dict) else {}
    except Exception:
        return {}


def _load_yaml_growth_block(yaml_path: str) -> dict[str, Any]:
    try:
        import yaml
        with open(yaml_path, encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
        raw = cfg.get("strategy_growth")
        return dict(raw) if isinstance(raw, dict) else {}
    except Exception:
        return {}


def _load_yaml_market_regime_block(yaml_path: str) -> dict[str, Any]:
    try:
        import yaml
        with open(yaml_path, encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
        raw = cfg.get("market_regime_adaptive")
        return dict(raw) if isinstance(raw, dict) else {}
    except Exception:
        return {}


def _load_yaml_telegram_block(yaml_path: str) -> dict[str, Any]:
    """binance/config.yaml 顶层 telegram 段（含 notify 等）。"""
    try:
        import yaml
        with open(yaml_path, encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
        raw = cfg.get("telegram")
        return dict(raw) if isinstance(raw, dict) else {}
    except Exception:
        return {}


def get_raw_db_config(session: Session) -> dict[str, Any]:
    try:
        row = session.get(TradingRuntimeSettings, SETTINGS_KEY)
    except ProgrammingError:
        logger.warning(
            "trading_runtime_settings 表不存在，请重启 Web 以执行 init_schema_and_tables；暂仅用 YAML",
        )
        return {}
    if row is None or not isinstance(row.config, dict):
        return {}
    return copy.deepcopy(row.config)


def ensure_runtime_settings_row(session: Session) -> TradingRuntimeSettings:
    try:
        row = session.get(TradingRuntimeSettings, SETTINGS_KEY)
    except ProgrammingError:
        raise RuntimeError("请先重启 Web 服务以创建 trading_runtime_settings 表") from None
    if row is None:
        row = TradingRuntimeSettings(singleton_key=SETTINGS_KEY, config={})
        session.add(row)
        session.commit()
        session.refresh(row)
    return row


def get_merged_config(session: Session, yaml_path: str) -> dict[str, Any]:
    """完整合并结果（仅内存，不写库）：yaml 默认值 + DB 覆盖。"""
    db = get_raw_db_config(session)
    y_adapt = _load_yaml_adaptive_block(yaml_path)
    y_growth = _load_yaml_growth_block(yaml_path)
    y_mreg = _load_yaml_market_regime_block(yaml_path)
    merged: dict[str, Any] = {
        "db_strategy_adaptive": _deep_merge(y_adapt, db.get("db_strategy_adaptive") or {}),
        "strategy_growth": _deep_merge(y_growth, db.get("strategy_growth") or {}),
        "market_regime_adaptive": _deep_merge(
            y_mreg, db.get("market_regime_adaptive") or {}
        ),
        "profile_hot_reload_sec": db.get("profile_hot_reload_sec", 120),
        "llm_adaptive": _deep_merge(
            {"enabled": False, "min_interval_sec": 3600, "auto_apply": False},
            db.get("llm_adaptive") or {},
        ),
        "telegram": _deep_merge(
            _deep_merge(
                _load_yaml_telegram_block(yaml_path),
                db.get("telegram") if isinstance(db.get("telegram"), dict) else {},
            ),
            telegram_block_from_env(),
        ),
    }
    # 允许顶层键直接存在 DB.config
    for k in ("profile_hot_reload_sec",):
        if k in db and db[k] is not None:
            merged[k] = db[k]
    return merged


def update_merged_config(session: Session, patch: dict[str, Any]) -> dict[str, Any]:
    """patch 写入 DB.config（浅层键替换 + 子 dict 合并）。"""
    row = ensure_runtime_settings_row(session)
    cur = row.config if isinstance(row.config, dict) else {}
    new_cfg = _deep_merge(cur, patch)
    row.config = new_cfg
    session.commit()
    session.refresh(row)
    return row.config


def get_effective_db_adaptive(session: Session, yaml_path: str):
    from strategy.db_adaptive import DbAdaptiveConfig

    m = get_merged_config(session, yaml_path)
    block = m.get("db_strategy_adaptive") or {}
    return DbAdaptiveConfig.from_yaml_dict(block)


def get_effective_strategy_growth(session: Session, yaml_path: str):
    from strategy.strategy_growth import GrowthConfig

    m = get_merged_config(session, yaml_path)
    block = m.get("strategy_growth") or {}
    return GrowthConfig.from_yaml_dict(block)


def get_effective_market_regime_adaptive(session: Session, yaml_path: str):
    from strategy.market_regime_adaptive import MarketRegimeAdaptiveConfig

    m = get_merged_config(session, yaml_path)
    block = m.get("market_regime_adaptive") or {}
    return MarketRegimeAdaptiveConfig.from_yaml_dict(block)


def get_profile_hot_reload_sec(session: Session, yaml_path: str) -> int:
    try:
        m = get_merged_config(session, yaml_path)
        v = int(m.get("profile_hot_reload_sec", 120))
        return max(0, min(v, 86_400))
    except Exception:
        return 120
