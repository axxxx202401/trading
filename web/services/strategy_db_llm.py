"""策略库（PostgreSQL）读写：供大模型 function calling 与路由层复用辅助逻辑。"""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session, joinedload

from web.models import StrategyTemplate, SymbolStrategyBinding
from web.services import trading_bot_service
from web.services.config_yaml import load_yaml_raw


def strategy_source_from_yaml(trading_root: Path) -> str:
    """兼容读取 config 中的 strategy_source；运行时策略固定来自 PostgreSQL。"""
    raw = load_yaml_raw(trading_root / "binance" / "config.yaml")
    if not isinstance(raw, dict):
        return "database"
    return str(raw.get("strategy_source", "database")).strip().lower()


def require_database_mode(trading_root: Path) -> str | None:
    """策略库写操作始终允许（参数仅存 PostgreSQL）；保留签名供调用方。"""
    _ = trading_root
    return None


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


def snapshot(trading_root: Path, db: Session) -> dict[str, Any]:
    """只读：templates + bindings + 当前 strategy_source。"""
    src = strategy_source_from_yaml(trading_root)
    rows_t = db.query(StrategyTemplate).order_by(StrategyTemplate.id.asc()).all()
    rows_b = (
        db.query(SymbolStrategyBinding)
        .options(joinedload(SymbolStrategyBinding.template))
        .order_by(SymbolStrategyBinding.sort_order.asc(), SymbolStrategyBinding.id.asc())
        .all()
    )
    return {
        "ok": True,
        "strategy_source": src,
        "database_writes_allowed": src == "database",
        "templates": [_tpl_out(t) for t in rows_t],
        "bindings": [_bind_out(tb) for tb in rows_b],
    }


def _restart_bot_if_any_enabled_binding(db: Session) -> dict[str, Any]:
    n = db.query(SymbolStrategyBinding).filter(SymbolStrategyBinding.enabled.is_(True)).count()
    if n <= 0:
        return {"restarted": False, "note": "无启用绑定，未重启机器人"}
    r = trading_bot_service.restart_bot()
    if r.get("ok") or r.get("error") == "already_running":
        trading_bot_service.set_desired_running(db, True)
    return {"restarted": True, "restart": r}


def create_template(
    trading_root: Path,
    db: Session,
    *,
    name: str,
    base_kind: str,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    err = require_database_mode(trading_root)
    if err:
        return {"ok": False, "error": err}
    bk = str(base_kind).strip().lower()
    if bk not in ("swing", "scalp"):
        return {"ok": False, "error": "base_kind 须为 swing 或 scalp"}
    nm = str(name).strip()
    if not nm:
        return {"ok": False, "error": "name 不能为空"}
    if db.query(StrategyTemplate).filter(StrategyTemplate.name == nm).first():
        return {"ok": False, "error": "模板名称已存在"}
    t = StrategyTemplate(name=nm, base_kind=bk, params=dict(params or {}))
    db.add(t)
    db.commit()
    db.refresh(t)
    rb = _restart_bot_if_any_enabled_binding(db)
    return {"ok": True, "item": _tpl_out(t), "after": rb}


def update_template(
    trading_root: Path,
    db: Session,
    *,
    template_id: int,
    name: str | None = None,
    base_kind: str | None = None,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    err = require_database_mode(trading_root)
    if err:
        return {"ok": False, "error": err}
    t = db.get(StrategyTemplate, int(template_id))
    if not t:
        return {"ok": False, "error": "模板不存在"}
    if name is not None:
        nm = str(name).strip()
        if not nm:
            return {"ok": False, "error": "name 不能为空"}
        o = db.query(StrategyTemplate).filter(StrategyTemplate.name == nm, StrategyTemplate.id != t.id).first()
        if o:
            return {"ok": False, "error": "模板名称已存在"}
        t.name = nm
    if base_kind is not None:
        bk = str(base_kind).strip().lower()
        if bk not in ("swing", "scalp"):
            return {"ok": False, "error": "base_kind 须为 swing 或 scalp"}
        t.base_kind = bk
    if params is not None:
        t.params = dict(params)
    db.commit()
    db.refresh(t)
    rb = _restart_bot_if_any_enabled_binding(db)
    return {"ok": True, "item": _tpl_out(t), "after": rb}


def delete_template(trading_root: Path, db: Session, *, template_id: int) -> dict[str, Any]:
    err = require_database_mode(trading_root)
    if err:
        return {"ok": False, "error": err}
    t = db.get(StrategyTemplate, int(template_id))
    if not t:
        return {"ok": False, "error": "模板不存在"}
    n = db.query(SymbolStrategyBinding).filter(SymbolStrategyBinding.template_id == t.id).count()
    if n:
        return {"ok": False, "error": f"仍有 {n} 条币种绑定引用此模板，请先解绑或改绑"}
    db.delete(t)
    db.commit()
    rb = _restart_bot_if_any_enabled_binding(db)
    return {"ok": True, "after": rb}


def create_binding(
    trading_root: Path,
    db: Session,
    *,
    symbol: str,
    template_id: int,
    capital_usdt: float,
    enabled: bool = True,
    sort_order: int = 0,
    extra_params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    err = require_database_mode(trading_root)
    if err:
        return {"ok": False, "error": err}
    sym = str(symbol).strip().upper()
    if len(sym) < 4:
        return {"ok": False, "error": "合约代码无效"}
    if db.query(SymbolStrategyBinding).filter(SymbolStrategyBinding.symbol == sym).first():
        return {"ok": False, "error": "该合约已绑定"}
    if not db.get(StrategyTemplate, int(template_id)):
        return {"ok": False, "error": "模板不存在"}
    if float(capital_usdt) <= 0:
        return {"ok": False, "error": "capital_usdt 须大于 0"}
    b = SymbolStrategyBinding(
        symbol=sym,
        template_id=int(template_id),
        capital_usdt=Decimal(str(capital_usdt)),
        enabled=bool(enabled),
        sort_order=int(sort_order),
        extra_params=extra_params,
    )
    db.add(b)
    db.commit()
    db.refresh(b)
    _ = b.template
    from web.routers.strategy_db import _auto_sync_bot_after_binding_change

    auto_bot = _auto_sync_bot_after_binding_change(db)
    return {"ok": True, "item": _bind_out(b), "auto_bot": auto_bot}


def update_binding(
    trading_root: Path,
    db: Session,
    *,
    binding_id: int,
    template_id: int | None = None,
    capital_usdt: float | None = None,
    enabled: bool | None = None,
    sort_order: int | None = None,
    extra_params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    err = require_database_mode(trading_root)
    if err:
        return {"ok": False, "error": err}
    b = db.get(SymbolStrategyBinding, int(binding_id))
    if not b:
        return {"ok": False, "error": "绑定不存在"}
    if template_id is not None:
        if not db.get(StrategyTemplate, int(template_id)):
            return {"ok": False, "error": "模板不存在"}
        b.template_id = int(template_id)
    if capital_usdt is not None:
        if float(capital_usdt) <= 0:
            return {"ok": False, "error": "capital_usdt 须大于 0"}
        b.capital_usdt = Decimal(str(capital_usdt))
    if enabled is not None:
        b.enabled = bool(enabled)
    if sort_order is not None:
        b.sort_order = int(sort_order)
    if extra_params is not None:
        b.extra_params = extra_params
    db.commit()
    db.refresh(b)
    _ = b.template
    from web.routers.strategy_db import _auto_sync_bot_after_binding_change

    auto_bot = _auto_sync_bot_after_binding_change(db)
    return {"ok": True, "item": _bind_out(b), "auto_bot": auto_bot}


def delete_binding(trading_root: Path, db: Session, *, binding_id: int) -> dict[str, Any]:
    err = require_database_mode(trading_root)
    if err:
        return {"ok": False, "error": err}
    b = db.get(SymbolStrategyBinding, int(binding_id))
    if not b:
        return {"ok": False, "error": "绑定不存在"}
    db.delete(b)
    db.commit()
    from web.routers.strategy_db import _auto_sync_bot_after_binding_change

    auto_bot = _auto_sync_bot_after_binding_change(db)
    return {"ok": True, "auto_bot": auto_bot}
