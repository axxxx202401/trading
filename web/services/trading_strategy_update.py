"""受控更新 PostgreSQL 中 swing/scalp 模板参数（供 LLM 工具调用）。"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def _template_profile(strategy_name: str):
    from strategy.profile import TradingProfile

    if strategy_name == "swing":
        return TradingProfile.swing()
    if strategy_name == "scalp":
        return TradingProfile.scalp()
    raise ValueError("strategy_name 须为 swing 或 scalp")


def _to_bool(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return bool(int(raw))
    s = str(raw).strip().lower()
    if s in ("1", "true", "yes", "on"):
        return True
    if s in ("0", "false", "no", "off", ""):
        return False
    raise ValueError(f"无法解析为布尔: {raw!r}")


def _coerce_field(field: str, raw: Any, template) -> Any:
    if field == "symbols":
        if raw is None:
            return None
        if not isinstance(raw, list):
            raise ValueError("symbols 须为字符串列表")
        cleaned = [str(x).strip().upper() for x in raw if str(x).strip()]
        return cleaned if cleaned else None

    old = getattr(template, field)
    if isinstance(old, bool):
        return _to_bool(raw)
    if isinstance(old, int):
        return int(float(raw))
    if isinstance(old, float):
        return float(raw)
    if isinstance(old, str):
        return str(raw)
    if old is not None:
        return type(old)(raw)

    if raw is None:
        return None
    if field == "max_hold_minutes":
        return int(raw)
    if field in ("max_daily_loss_usdt", "max_risk_usdt_per_trade"):
        return float(raw)
    raise ValueError(f"字段 {field} 在模板中为 None，无法自动推断类型")


def _sanity_check(field: str, value: Any) -> None:
    if value is None:
        return
    if field == "capital" and (value < 1 or value > 50_000_000):
        raise ValueError("capital 建议在 1～50000000 之间")
    if field == "scan_interval" and (value < 5 or value > 86400):
        raise ValueError("scan_interval 建议在 5～86400 秒之间")
    if field == "entry_threshold" and (value < 0.1 or value > 50):
        raise ValueError("entry_threshold 建议在 0.1～50 之间")
    if field == "daily_loss_limit" and (value < 0.001 or value > 0.99):
        raise ValueError("daily_loss_limit 建议在 0.001～0.99 之间")


def apply_strategy_updates(
    trading_root: Path,
    strategy_name: str,
    updates: dict[str, Any],
) -> dict[str, Any]:
    """
    合并 updates 到 PostgreSQL 中对应 base_kind 的一条 StrategyTemplate.params。
    仅允许 strategy.profile.STRATEGY_CONFIG_KEYS 中的键。
    """
    from strategy.profile import STRATEGY_CONFIG_KEYS

    sn = (strategy_name or "").strip().lower()
    if sn not in ("swing", "scalp"):
        return {"ok": False, "error": "strategy_name 须为 swing 或 scalp"}

    if not isinstance(updates, dict) or not updates:
        return {"ok": False, "error": "updates 须为非空对象"}

    bad = [k for k in updates if k not in STRATEGY_CONFIG_KEYS]
    if bad:
        return {
            "ok": False,
            "error": f"不允许的字段: {bad}；允许: {sorted(STRATEGY_CONFIG_KEYS)}",
        }

    template = _template_profile(sn)
    coerced: dict[str, Any] = {}
    try:
        for k, v in updates.items():
            coerced[k] = _coerce_field(k, v, template)
            _sanity_check(k, coerced[k])
    except (TypeError, ValueError) as e:
        return {"ok": False, "error": str(e)}

    try:
        from web.database import SessionLocal
        from web.models import StrategyTemplate
    except Exception as e:
        return {"ok": False, "error": f"无法连接数据库: {e}"}

    _ = trading_root
    with SessionLocal() as db:
        t = (
            db.query(StrategyTemplate)
            .filter(StrategyTemplate.base_kind == sn)
            .order_by(StrategyTemplate.id.asc())
            .first()
        )
        if t is None:
            return {"ok": False, "error": f"未找到 base_kind={sn} 的策略模板，请先在 Web 策略库创建"}
        params = dict(t.params or {})
        before = {k: params.get(k) for k in coerced}
        for k, val in coerced.items():
            params[k] = val
        t.params = params
        db.commit()

    logger.info(
        "LLM/工具更新策略模板 %s: %s",
        sn,
        {k: (before.get(k), coerced[k]) for k in coerced if before.get(k) != coerced[k]},
    )

    merged_preview: dict[str, Any] = {}
    try:
        from web.services.trading_strategy_context import trading_strategy_snapshot_json

        merged_preview = trading_strategy_snapshot_json(trading_root)
    except Exception:
        pass

    return {
        "ok": True,
        "strategy_name": sn,
        "written_keys": list(coerced.keys()),
        "restart_required": (
            "参数已写入 PostgreSQL；内嵌机器人若运行中将在热重载周期内拉取新模板。"
        ),
        "merged_strategies_preview": merged_preview.get("strategies_resolved")
        if isinstance(merged_preview, dict) and merged_preview.get("ok")
        else None,
    }
