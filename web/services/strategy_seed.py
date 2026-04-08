"""首次部署或空库时，用代码内 TradingProfile 默认写入策略模板（params 为唯一参数源）。"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from web.models import StrategyTemplate

log = logging.getLogger("web")

_BASELINE_TEMPLATES: list[tuple[str, str, str]] = [
    ("Swing（默认）", "swing", "swing"),
    ("Scalp（默认）", "scalp", "scalp"),
    ("Turbo（默认）", "turbo", "turbo"),
]


def seed_baseline_strategy_templates_if_empty(session: Session, trading_root: Path) -> dict[str, Any]:
    """
    若 strategy_templates 无任何行，则从 ``TradingProfile.swing()`` / ``scalp()`` / ``turbo()``
    序列化写入。不读 config.yaml，避免双源；不创建合约绑定（由 Web 配置）。
    """
    n = session.query(StrategyTemplate).count()
    if n > 0:
        _ensure_turbo_template_exists(session)
        return {"seeded": False, "reason": "templates_already_exist", "count": n}

    from strategy.profile import TradingProfile, trading_profile_to_template_params

    factories = {"swing": TradingProfile.swing, "scalp": TradingProfile.scalp, "turbo": TradingProfile.turbo}
    count = 0
    for display_name, base_kind, factory_key in _BASELINE_TEMPLATES:
        params = trading_profile_to_template_params(factories[factory_key]())
        session.add(StrategyTemplate(name=display_name, base_kind=base_kind, params=params))
        count += 1
    session.commit()
    return {"seeded": True, "source": "TradingProfile.swing/scalp/turbo", "templates": count}


def _ensure_turbo_template_exists(session: Session) -> None:
    """已有模板时，确保 turbo 模板也存在（兼容旧库升级）。"""
    exists = session.query(StrategyTemplate).filter(StrategyTemplate.base_kind == "turbo").first()
    if exists:
        return
    from strategy.profile import TradingProfile, trading_profile_to_template_params

    params = trading_profile_to_template_params(TradingProfile.turbo())
    session.add(StrategyTemplate(name="Turbo（默认）", base_kind="turbo", params=params))
    session.commit()
    log.info("已补充创建 Turbo 策略模板")
