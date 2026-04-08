"""telegram_notify_catalog 与运行时合并相关断言。"""
from __future__ import annotations

from web.services.telegram_notify_catalog import (
    TELEGRAM_NOTIFY_CATALOG,
    catalog_as_json,
)


def test_catalog_keys_unique() -> None:
    keys = [t[0] for t in TELEGRAM_NOTIFY_CATALOG]
    assert len(keys) == len(set(keys)), f"duplicate keys: {keys}"


def test_catalog_as_json_shape() -> None:
    rows = catalog_as_json()
    assert len(rows) == len(TELEGRAM_NOTIFY_CATALOG)
    for r in rows:
        assert set(r.keys()) == {"key", "label", "default"}
        assert isinstance(r["key"], str) and r["key"]
        assert isinstance(r["label"], str)
        assert isinstance(r["default"], bool)
