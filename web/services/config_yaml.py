"""敏感键脱敏与 dict 深度合并（历史文件名保留；已不再读写 YAML）。"""
from __future__ import annotations

from typing import Any

SENSITIVE_KEYS: set[str] = {
    "api_key",
    "secret_key",
    "mainnet_api_key",
    "mainnet_secret_key",
    "bot_token",
    "omlx_api_key",
}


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
