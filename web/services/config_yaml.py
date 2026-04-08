"""读写 binance/config.yaml；密钥空字符串表示不覆盖。"""
from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ruamel.yaml import YAML

SENSITIVE_KEYS: set[str] = {
    "api_key",
    "secret_key",
    "mainnet_api_key",
    "mainnet_secret_key",
    "bot_token",
    "omlx_api_key",
}


def _yaml() -> YAML:
    y = YAML()
    y.preserve_quotes = True
    y.indent(mapping=2, sequence=4, offset=2)
    return y


def load_yaml_raw(path: Path) -> Any:
    if not path.is_file():
        return {}
    with open(path, encoding="utf-8") as f:
        return _yaml().load(f) or {}


def mask_secrets(obj: Any, parent_key: str = "") -> Any:
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            lk = str(k).lower()
            if lk in SENSITIVE_KEYS and v and str(v).strip() and str(v).strip() != "***":
                out[k] = "***"
            else:
                out[k] = mask_secrets(v, k)
        return out
    if isinstance(obj, list):
        return [mask_secrets(i, parent_key) for i in obj]
    return obj


def deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """patch 覆盖 base；敏感键若为 ''、null 或 '***' 则保留 base。"""
    out = dict(base)
    for k, v in patch.items():
        if v == "***":
            continue
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            lk = str(k).lower()
            if lk in SENSITIVE_KEYS:
                if v is None or str(v).strip() in ("", "***"):
                    continue
            out[k] = v
    return out


def backup_and_write(path: Path, data: Any) -> str:
    if path.is_file():
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        bak = path.with_suffix(path.suffix + f".bak.{ts}")
        shutil.copy2(path, bak)
        backup_name = str(bak)
    else:
        backup_name = ""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        _yaml().dump(data, f)
    return backup_name
