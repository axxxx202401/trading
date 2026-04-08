"""PostgreSQL 策略模板与币种绑定 CRUD，并同步到 binance/config.yaml。"""
from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, joinedload

from web.deps import get_db_session, require_token
from web.models import StrategyTemplate, SymbolStrategyBinding
from web.services import trading_bot_service
from web.services.config_yaml import load_yaml_raw
from web.services.strategy_db_export import (
    activate_database_only_strategy_source,
    apply_db_strategies_to_config_yaml,
    import_from_config_yaml_to_db,
)
from web.settings import get_settings

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/strategy-db", tags=["strategy-db"])


def _auto_sync_bot_after_binding_change(db: Session) -> dict[str, Any]:
    """
    绑定改动后增量同步机器人：
    - 机器人运行中 → 触发热重载（增/删/更新实例），不全量重启
    - 机器人未运行且有启用绑定 → 启动
    - 无启用绑定 → 停止
    """
    enabled_count = (
        db.query(SymbolStrategyBinding)
        .filter(SymbolStrategyBinding.enabled.is_(True))
        .count()
    )
    if enabled_count == 0:
        r = trading_bot_service.stop_bot()
        if r.get("ok") or r.get("error") == "not_running":
            trading_bot_service.set_desired_running(db, False)
        return {"action": "stop", "enabled_bindings": 0, "result": r}

    if trading_bot_service.is_running():
        bot = trading_bot_service._bot_instance
        if bot is not None:
            try:
                bot._maybe_hot_reload_profiles_from_db(force=True)
            except Exception as e:
                logger.warning("增量热重载失败: %s", e)
        trading_bot_service.set_desired_running(db, True)
        return {"action": "hot_reload", "enabled_bindings": enabled_count}

    r = trading_bot_service.start_bot()
    if r.get("ok") or r.get("error") == "already_running":
        trading_bot_service.set_desired_running(db, True)
    return {"action": "start", "enabled_bindings": enabled_count, "result": r}


class TemplateCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=128)
    base_kind: Literal["swing", "scalp", "turbo"]
    params: dict[str, Any] = Field(default_factory=dict)


class TemplateUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=128)
    base_kind: Literal["swing", "scalp", "turbo"] | None = None
    params: dict[str, Any] | None = None


class CopyTemplateBody(BaseModel):
    """复制策略模板；不传 name 时默认为「原名（副本）」并自动避重。"""

    name: str | None = Field(None, max_length=128)


class BindingCreate(BaseModel):
    symbol: str = Field(..., min_length=4, max_length=32)
    template_id: int
    capital_usdt: float = Field(..., gt=0)
    enabled: bool = True
    sort_order: int = 0
    extra_params: dict[str, Any] | None = None


class BindingUpdate(BaseModel):
    template_id: int | None = None
    capital_usdt: float | None = Field(None, gt=0)
    enabled: bool | None = None
    sort_order: int | None = None
    extra_params: dict[str, Any] | None = None


def _tpl_out(t: StrategyTemplate) -> dict[str, Any]:
    return {
        "id": t.id,
        "name": t.name,
        "base_kind": t.base_kind,
        "params": t.params or {},
        "created_at": t.created_at.isoformat() if t.created_at else None,
        "updated_at": t.updated_at.isoformat() if t.updated_at else None,
    }


def _bind_out(b: SymbolStrategyBinding) -> dict[str, Any]:
    return {
        "id": b.id,
        "symbol": b.symbol,
        "template_id": b.template_id,
        "capital_usdt": float(b.capital_usdt),
        "enabled": b.enabled,
        "sort_order": b.sort_order,
        "extra_params": b.extra_params,
        "template_name": b.template.name if b.template else None,
        "base_kind": b.template.base_kind if b.template else None,
    }


def _default_template_params(kind: Literal["swing", "scalp", "turbo"]) -> dict[str, Any]:
    """按 strategy/profile.py 的默认参数展开完整模板字段。"""
    from strategy.profile import STRATEGY_CONFIG_KEYS, TradingProfile

    factories = {"swing": TradingProfile.swing, "scalp": TradingProfile.scalp, "turbo": TradingProfile.turbo}
    p = factories[kind]()
    out: dict[str, Any] = {}
    for k in STRATEGY_CONFIG_KEYS:
        v = getattr(p, k, None)
        if v is None:
            continue
        out[k] = list(v) if isinstance(v, list) else v
    out["enabled"] = bool(out.get("enabled", True))
    return out


@router.get("/templates")
def list_templates(
    db: Session = Depends(get_db_session),
    _: str = Depends(require_token),
):
    rows = db.query(StrategyTemplate).order_by(StrategyTemplate.id.asc()).all()
    return {"items": [_tpl_out(t) for t in rows]}


@router.post("/templates")
def create_template(
    body: TemplateCreate,
    db: Session = Depends(get_db_session),
    _: str = Depends(require_token),
):
    if db.query(StrategyTemplate).filter(StrategyTemplate.name == body.name.strip()).first():
        raise HTTPException(400, "模板名称已存在")
    t = StrategyTemplate(
        name=body.name.strip(),
        base_kind=body.base_kind,
        params=body.params or {},
    )
    db.add(t)
    db.commit()
    db.refresh(t)
    return {"ok": True, "item": _tpl_out(t)}


@router.post("/templates/fill-default-params")
def fill_default_template_params(
    db: Session = Depends(get_db_session),
    _: str = Depends(require_token),
):
    """
    将 swing/scalp 模板的 params 回填为 strategy/profile.py 的完整默认参数。
    仅补键，不覆盖模板中已显式设置的值。
    """
    rows = db.query(StrategyTemplate).filter(StrategyTemplate.base_kind.in_(("swing", "scalp", "turbo"))).all()
    updated = 0
    for t in rows:
        kind = str(t.base_kind).strip().lower()
        if kind not in ("swing", "scalp", "turbo"):
            continue
        defaults = _default_template_params(kind)  # type: ignore[arg-type]
        merged = dict(defaults)
        merged.update(dict(t.params or {}))
        if merged != (t.params or {}):
            t.params = merged
            updated += 1
    db.commit()
    return {"ok": True, "updated": updated, "templates": len(rows)}


@router.put("/templates/{tid}")
def update_template(
    tid: int,
    body: TemplateUpdate,
    db: Session = Depends(get_db_session),
    _: str = Depends(require_token),
):
    t = db.get(StrategyTemplate, tid)
    if not t:
        raise HTTPException(404, "模板不存在")
    if body.name is not None:
        o = db.query(StrategyTemplate).filter(StrategyTemplate.name == body.name.strip(), StrategyTemplate.id != tid).first()
        if o:
            raise HTTPException(400, "模板名称已存在")
        t.name = body.name.strip()
    if body.base_kind is not None:
        t.base_kind = body.base_kind
    if body.params is not None:
        t.params = body.params
    db.commit()
    db.refresh(t)
    return {"ok": True, "item": _tpl_out(t)}


@router.post("/templates/{tid}/copy")
def copy_template(
    tid: int,
    body: CopyTemplateBody = CopyTemplateBody(),
    db: Session = Depends(get_db_session),
    _: str = Depends(require_token),
):
    src = db.get(StrategyTemplate, tid)
    if not src:
        raise HTTPException(404, "模板不存在")
    base = (body.name or "").strip() or f"{src.name}（副本）"
    name = base
    n = 2
    while db.query(StrategyTemplate).filter(StrategyTemplate.name == name).first():
        name = f"{base} ({n})"
        n += 1
    dup = StrategyTemplate(
        name=name,
        base_kind=src.base_kind,
        params=dict(src.params or {}),
    )
    db.add(dup)
    db.commit()
    db.refresh(dup)
    return {"ok": True, "item": _tpl_out(dup)}


@router.delete("/templates/{tid}")
def delete_template(
    tid: int,
    db: Session = Depends(get_db_session),
    _: str = Depends(require_token),
):
    t = db.get(StrategyTemplate, tid)
    if not t:
        raise HTTPException(404, "模板不存在")
    n = db.query(SymbolStrategyBinding).filter(SymbolStrategyBinding.template_id == tid).count()
    if n:
        raise HTTPException(400, f"仍有 {n} 条币种绑定引用此模板，请先解绑")
    db.delete(t)
    db.commit()
    return {"ok": True}


@router.get("/bindings")
def list_bindings(
    db: Session = Depends(get_db_session),
    _: str = Depends(require_token),
):
    rows = (
        db.query(SymbolStrategyBinding)
        .options(joinedload(SymbolStrategyBinding.template))
        .order_by(SymbolStrategyBinding.sort_order.asc(), SymbolStrategyBinding.id.asc())
        .all()
    )
    return {"items": [_bind_out(b) for b in rows]}


@router.post("/bindings")
def create_binding(
    body: BindingCreate,
    db: Session = Depends(get_db_session),
    _: str = Depends(require_token),
):
    sym = body.symbol.strip().upper()
    if db.query(SymbolStrategyBinding).filter(SymbolStrategyBinding.symbol == sym).first():
        raise HTTPException(400, "该合约已绑定")
    tpl = db.get(StrategyTemplate, body.template_id)
    if not tpl:
        raise HTTPException(400, "模板不存在")
    snapshot = dict(tpl.params or {})
    if body.extra_params:
        snapshot.update(body.extra_params)
    b = SymbolStrategyBinding(
        symbol=sym,
        template_id=body.template_id,
        capital_usdt=Decimal(str(body.capital_usdt)),
        enabled=body.enabled,
        sort_order=body.sort_order,
        extra_params=snapshot,
    )
    db.add(b)
    db.commit()
    db.refresh(b)
    _ = b.template
    auto_bot = _auto_sync_bot_after_binding_change(db)
    return {"ok": True, "item": _bind_out(b), "auto_bot": auto_bot}


@router.put("/bindings/{bid}")
def update_binding(
    bid: int,
    body: BindingUpdate,
    db: Session = Depends(get_db_session),
    _: str = Depends(require_token),
):
    b = db.get(SymbolStrategyBinding, bid)
    if not b:
        raise HTTPException(404, "绑定不存在")
    tpl_changed = False
    if body.template_id is not None and body.template_id != b.template_id:
        new_tpl = db.get(StrategyTemplate, body.template_id)
        if not new_tpl:
            raise HTTPException(400, "模板不存在")
        b.template_id = body.template_id
        b.extra_params = dict(new_tpl.params or {})
        tpl_changed = True
    if body.capital_usdt is not None:
        b.capital_usdt = Decimal(str(body.capital_usdt))
    if body.enabled is not None:
        b.enabled = body.enabled
    if body.sort_order is not None:
        b.sort_order = body.sort_order
    if body.extra_params is not None and not tpl_changed:
        b.extra_params = body.extra_params
    db.commit()
    db.refresh(b)
    _ = b.template
    auto_bot = _auto_sync_bot_after_binding_change(db)
    return {"ok": True, "item": _bind_out(b), "auto_bot": auto_bot}


@router.delete("/bindings/{bid}")
def delete_binding(
    bid: int,
    db: Session = Depends(get_db_session),
    _: str = Depends(require_token),
):
    b = db.get(SymbolStrategyBinding, bid)
    if not b:
        raise HTTPException(404, "绑定不存在")
    db.delete(b)
    db.commit()
    auto_bot = _auto_sync_bot_after_binding_change(db)
    return {"ok": True, "auto_bot": auto_bot}


@router.post("/apply-to-yaml")
def apply_to_yaml(
    db: Session = Depends(get_db_session),
    _: str = Depends(require_token),
):
    s = get_settings()
    out = apply_db_strategies_to_config_yaml(db, s.trading_root)
    out["warnings"] = out.get("warnings") or []
    return out


@router.post("/apply-and-restart")
def apply_and_restart(
    db: Session = Depends(get_db_session),
    _: str = Depends(require_token),
):
    """
    一键生效策略（纯数据库模式）：
    仅在 strategy_source=database 时可用，直接重启内嵌机器人（重新 load_bot_runtime）。
    不再向 YAML 写回 strategies/symbol_*，避免与数据库双写。
    """
    s = get_settings()
    raw = load_yaml_raw(s.trading_root / "binance" / "config.yaml")
    src = "yaml"
    if isinstance(raw, dict):
        src = str(raw.get("strategy_source", "yaml")).strip().lower()
    if src != "database":
        raise HTTPException(400, "当前不是 database 模式。请先执行迁移到纯数据库策略。")
    out: dict[str, Any] = {
        "ok": True,
        "strategy_source": src,
        "note": "strategy_source=database，机器人将从 PostgreSQL 读取策略",
    }
    r = trading_bot_service.restart_bot()
    out["restart"] = r
    if r.get("ok") or r.get("error") == "already_running":
        trading_bot_service.set_desired_running(db, True)
    return out


class MigrateToDatabaseBody(BaseModel):
    """一键迁移到纯数据库策略。"""

    import_from_yaml_first: bool = True
    strip_yaml_keys: bool = True


@router.post("/migrate-to-database-and-restart")
def migrate_to_database_and_restart(
    body: MigrateToDatabaseBody,
    db: Session = Depends(get_db_session),
    _: str = Depends(require_token),
):
    """
    一次性迁移：
    1) 可选从 YAML 导入模板/绑定到 DB；
    2) 写 strategy_source=database；
    3) 可选删除 YAML 中 strategies/symbol_*；
    4) 重启内嵌机器人使配置立即生效。
    """
    s = get_settings()
    try:
        migrate = activate_database_only_strategy_source(
            db,
            s.trading_root,
            import_from_yaml_first=body.import_from_yaml_first,
            strip_yaml_keys=body.strip_yaml_keys,
        )
        r = trading_bot_service.restart_bot()
        if r.get("ok") or r.get("error") == "already_running":
            trading_bot_service.set_desired_running(db, True)
        return {"ok": True, "migrate": migrate, "restart": r}
    except Exception as e:
        db.rollback()
        raise HTTPException(500, str(e)) from e


@router.post("/import-from-yaml")
def import_from_yaml(
    db: Session = Depends(get_db_session),
    _: str = Depends(require_token),
):
    s = get_settings()
    try:
        r = import_from_config_yaml_to_db(db, s.trading_root)
        return r
    except Exception as e:
        db.rollback()
        raise HTTPException(500, str(e)) from e


class ActivateDatabaseSourceBody(BaseModel):
    """启用「策略仅来自 PostgreSQL」：写 strategy_source: database，可选从 YAML 导入后删除策略段。"""

    import_from_yaml_first: bool = True
    strip_yaml_keys: bool = True


@router.post("/activate-database-source")
def activate_database_source(
    body: ActivateDatabaseSourceBody,
    db: Session = Depends(get_db_session),
    _: str = Depends(require_token),
):
    """先把 YAML 策略同步进库（可选），再在 config.yaml 设置 strategy_source: database 并可选移除 strategies/symbol_* 等键。"""
    s = get_settings()
    try:
        return activate_database_only_strategy_source(
            db,
            s.trading_root,
            import_from_yaml_first=body.import_from_yaml_first,
            strip_yaml_keys=body.strip_yaml_keys,
        )
    except Exception as e:
        db.rollback()
        raise HTTPException(500, str(e)) from e
