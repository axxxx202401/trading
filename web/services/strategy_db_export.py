"""将 PostgreSQL 中的策略模板与币种绑定导出为 config.yaml 片段（symbol_strategies 模式）。"""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from web.services.config_yaml import backup_and_write, load_yaml_raw


def _deep_merge_dict(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    out = dict(a)
    for k, v in b.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge_dict(out[k], v)
        else:
            out[k] = v
    return out


def build_yaml_patch_from_db(session: Session) -> tuple[dict[str, Any], list[str]]:
    """
    返回 (根配置中要写入/替换的键字典, 警告信息列表)。
    使用 symbol_strategies + symbol_overrides + strategies.swing/scalp 模板。
    """
    from web.models import StrategyTemplate, SymbolStrategyBinding

    warnings: list[str] = []
    templates = session.query(StrategyTemplate).order_by(StrategyTemplate.id.asc()).all()
    bindings = (
        session.query(SymbolStrategyBinding)
        .order_by(SymbolStrategyBinding.sort_order.asc(), SymbolStrategyBinding.id.asc())
        .all()
    )

    active = [b for b in bindings if b.enabled]
    if not active:
        warnings.append("无启用的币种绑定，将移除 symbol_strategies 并仅写入 strategies 模板块")
        return {
            "__db_bindings_empty__": True,
            "strategies": _strategies_block_from_templates(templates),
        }, warnings

    tpl_by_kind: dict[str, Any] = {}
    for t in templates:
        kind = str(t.base_kind).strip().lower()
        if kind not in tpl_by_kind:
            tpl_by_kind[kind] = t

    strategies: dict[str, Any] = {}
    for kind in ("swing", "scalp", "turbo"):
        tpl = tpl_by_kind.get(kind)
        strategies[kind] = _merge_enabled(tpl.params if tpl else {})

    symbol_strategies: dict[str, str] = {}
    symbol_overrides: dict[str, Any] = {}
    symbols: list[str] = []

    for b in active:
        tpl = session.get(StrategyTemplate, b.template_id)
        if tpl is None:
            warnings.append(f"绑定 id={b.id} 模板已删除，跳过 {b.symbol}")
            continue
        sym = str(b.symbol).strip().upper()
        symbols.append(sym)
        symbol_strategies[sym] = tpl.base_kind
        if b.extra_params:
            ov = dict(b.extra_params)
        else:
            ov = dict(tpl.params or {})
        ov["capital"] = float(b.capital_usdt)
        symbol_overrides[sym] = ov

    patch = {
        "strategies": strategies,
        "symbols": symbols,
        "symbol_strategies": symbol_strategies,
        "symbol_overrides": symbol_overrides,
    }
    return patch, warnings


def _merge_enabled(params: dict[str, Any]) -> dict[str, Any]:
    out = dict(params or {})
    out.setdefault("enabled", True)
    return out


def _strategies_block_from_templates(templates: list[Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for kind in ("swing", "scalp", "turbo"):
        tpl = next((t for t in templates if t.base_kind == kind), None)
        out[kind] = _merge_enabled(tpl.params if tpl else {})
    return out


def apply_db_strategies_to_config_yaml(session: Session, trading_root: Path) -> dict[str, Any]:
    """合并写入 binance/config.yaml，保留 binance/telegram/llm 等。"""
    path = trading_root / "binance" / "config.yaml"
    cfg = load_yaml_raw(path)
    if not isinstance(cfg, dict):
        cfg = {}

    patch, warnings = build_yaml_patch_from_db(session)

    write_patch = {k: v for k, v in patch.items() if not str(k).startswith("__")}

    if write_patch.get("symbol_strategies"):
        for k, v in write_patch.items():
            cfg[k] = v
    else:
        for k in ("symbol_strategies", "symbol_overrides", "symbols"):
            cfg.pop(k, None)
        if "strategies" in write_patch:
            cfg["strategies"] = write_patch["strategies"]

    bak = backup_and_write(path, cfg)
    return {
        "ok": True,
        "backup": bak,
        "warnings": warnings,
        "path": str(path),
    }


def import_from_config_yaml_to_db(session: Session, trading_root: Path) -> dict[str, Any]:
    """从 config.yaml 导入到 DB：支持 symbol_strategies 模式或 legacy 双策略。"""
    from web.models import StrategyTemplate, SymbolStrategyBinding

    path = trading_root / "binance" / "config.yaml"
    raw = load_yaml_raw(path)
    if not isinstance(raw, dict):
        raw = {}

    strategies = raw.get("strategies") or {}
    swing_c = strategies.get("swing") if isinstance(strategies.get("swing"), dict) else {}
    scalp_c = strategies.get("scalp") if isinstance(strategies.get("scalp"), dict) else {}

    # upsert 两个模板（按名称唯一）
    def upsert_template(name: str, kind: str, params: dict[str, Any]) -> StrategyTemplate:
        t = session.query(StrategyTemplate).filter(StrategyTemplate.name == name).one_or_none()
        if t is None:
            t = StrategyTemplate(name=name, base_kind=kind, params=params or {})
            session.add(t)
        else:
            t.base_kind = kind
            t.params = params or {}
        session.flush()
        return t

    swing_tpl = upsert_template("Swing（自 YAML）", "swing", dict(swing_c))
    scalp_tpl = upsert_template("Scalp（自 YAML）", "scalp", dict(scalp_c))

    session.query(SymbolStrategyBinding).delete(synchronize_session=False)

    ss = raw.get("symbol_strategies")
    ov = raw.get("symbol_overrides") or {}
    syms = raw.get("symbols")

    if isinstance(ss, dict) and ss:
        sym_list = _normalize_symbols_list(syms) if syms else sorted(str(k).strip().upper() for k in ss)
        for i, sym in enumerate(sym_list):
            kind = str(ss.get(sym, "")).strip().lower()
            if kind not in ("swing", "scalp"):
                continue
            tpl = swing_tpl if kind == "swing" else scalp_tpl
            cap = ov.get(sym, {}).get("capital") if isinstance(ov.get(sym), dict) else None
            if cap is None:
                cap = (tpl.params or {}).get("capital") or (4000 if kind == "swing" else 1000)
            extra = dict(ov[sym]) if isinstance(ov.get(sym), dict) else {}
            if "capital" in extra:
                del extra["capital"]
            b = SymbolStrategyBinding(
                symbol=sym,
                template_id=tpl.id,
                capital_usdt=Decimal(str(cap)),
                enabled=True,
                sort_order=i,
                extra_params=extra or None,
            )
            session.add(b)
    else:
        # legacy：用默认三币，BTC→swing，ETH/SOL→scalp
        default_map = [("BTCUSDT", swing_tpl), ("ETHUSDT", scalp_tpl), ("SOLUSDT", scalp_tpl)]
        for i, (sym, tpl) in enumerate(default_map):
            cap = (tpl.params or {}).get("capital") or (4000 if tpl.base_kind == "swing" else 1000)
            session.add(
                SymbolStrategyBinding(
                    symbol=sym,
                    template_id=tpl.id,
                    capital_usdt=Decimal(str(cap)),
                    enabled=True,
                    sort_order=i,
                    extra_params=None,
                )
            )

    session.commit()
    return {
        "ok": True,
        "templates": session.query(StrategyTemplate).count(),
        "bindings": session.query(SymbolStrategyBinding).count(),
    }


def _normalize_symbols_list(raw: Any) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    return [str(x).strip().upper() for x in raw if str(x).strip()]


def activate_database_only_strategy_source(
    session: Session,
    trading_root: Path,
    *,
    import_from_yaml_first: bool,
    strip_yaml_keys: bool,
) -> dict[str, Any]:
    """
    将 config.yaml 中 strategy_source 设为 database，交易进程将仅从 PostgreSQL 读策略。
    可选：先把当前 YAML 中的 strategies / symbol_* 导入数据库；可选：从 YAML 删除这些键（保留 binance/telegram/llm 等）。
    """
    path = trading_root / "binance" / "config.yaml"
    if import_from_yaml_first:
        import_from_config_yaml_to_db(session, trading_root)
    cfg = load_yaml_raw(path)
    if not isinstance(cfg, dict):
        cfg = {}
    cfg["strategy_source"] = "database"
    if strip_yaml_keys:
        for k in ("strategies", "symbols", "symbol_strategies", "symbol_overrides"):
            cfg.pop(k, None)
    bak = backup_and_write(path, cfg)
    return {
        "ok": True,
        "backup": bak,
        "path": str(path),
        "stripped_strategy_keys": strip_yaml_keys,
        "imported_from_yaml_first": import_from_yaml_first,
    }
