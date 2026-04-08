"""受控更新 binance/config.yaml 中的 strategies.swing / strategies.scalp（供 LLM 工具调用）。"""
from __future__ import annotations

import logging
import shutil
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def _load_ruamel():
    try:
        from ruamel.yaml import YAML
    except ImportError as e:
        raise ImportError("需要安装 ruamel.yaml（requirements-web.txt 已含）") from e
    y = YAML()
    y.preserve_quotes = True
    y.indent(mapping=2, sequence=4, offset=2)
    return y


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
    合并 updates 到 config.yaml 的 strategies.<name>，写入前备份 config.yaml.bak。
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

    cfg_path = trading_root / "binance" / "config.yaml"
    if not cfg_path.is_file():
        return {"ok": False, "error": f"未找到 {cfg_path}"}

    template = _template_profile(sn)
    coerced: dict[str, Any] = {}
    try:
        for k, v in updates.items():
            coerced[k] = _coerce_field(k, v, template)
            _sanity_check(k, coerced[k])
    except (TypeError, ValueError) as e:
        return {"ok": False, "error": str(e)}

    yaml_inst = _load_ruamel()
    try:
        with open(cfg_path, encoding="utf-8") as f:
            data = yaml_inst.load(f)
    except Exception as e:
        return {"ok": False, "error": f"读取 YAML 失败: {e}"}

    if data is None:
        data = {}
    if not isinstance(data, dict):
        return {"ok": False, "error": "根配置须为 YAML mapping"}

    strategies = data.get("strategies")
    if strategies is None or not isinstance(strategies, dict):
        data["strategies"] = {}
        strategies = data["strategies"]

    block = strategies.get(sn)
    if block is None or not isinstance(block, dict):
        strategies[sn] = {}
        block = strategies[sn]

    before = dict(block)
    for k, val in coerced.items():
        block[k] = val

    bak = cfg_path.with_suffix(".yaml.bak")
    try:
        shutil.copy2(cfg_path, bak)
    except OSError as e:
        logger.warning("备份 config 失败: %s", e)

    try:
        with open(cfg_path, "w", encoding="utf-8") as f:
            yaml_inst.dump(data, f)
    except Exception as e:
        return {"ok": False, "error": f"写入失败: {e}；已尝试保留 {bak}"}

    logger.info(
        "LLM/工具更新策略 %s: %s",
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
        "backup_path": str(bak),
        "restart_required": (
            "修改已写入 binance/config.yaml。正在运行的 python main.py 不会自动重载策略参数，"
            "请重启主程序后生效。"
        ),
        "merged_strategies_preview": merged_preview.get("strategies_resolved")
        if isinstance(merged_preview, dict) and merged_preview.get("ok")
        else None,
    }
