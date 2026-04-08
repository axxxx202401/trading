"""
币安 API 配置管理
支持从环境变量、YAML 文件或直接传参加载
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml


class BinanceConfig:
    """币安 U 本位合约 API 配置"""

    LIVE_REST_URL = "https://fapi.binance.com"
    LIVE_WS_URL = "wss://fstream.binance.com"

    TESTNET_REST_URL = "https://testnet.binancefuture.com"
    TESTNET_WS_URL = "wss://stream.binancefuture.com"

    def __init__(
        self,
        api_key: str | None = None,
        secret_key: str | None = None,
        testnet: bool | None = None,
        config_file: str | None = None,
    ):
        if config_file and Path(config_file).exists():
            self._load_from_file(config_file)
        else:
            auto = self._find_config_file()
            if auto:
                self._load_from_file(auto)
            else:
                self._load_from_env()

        if api_key:
            self.api_key = api_key
        if secret_key:
            self.secret_key = secret_key

        if testnet is not None:
            self.testnet = testnet
        if not hasattr(self, "extra_data_from_mainnet"):
            self.extra_data_from_mainnet = True
        if not hasattr(self, "mainnet_api_key"):
            self.mainnet_api_key = ""
        if not hasattr(self, "mainnet_secret_key"):
            self.mainnet_secret_key = ""
        if not hasattr(self, "dual_position_mode"):
            self.dual_position_mode = False

        self._apply_binance_env_overrides()

        if not self.api_key or not self.secret_key:
            raise ValueError("缺少必要的 API 配置参数 (api_key, secret_key)")

        if self.testnet and self.extra_data_from_mainnet:
            if not self.mainnet_api_key or not self.mainnet_secret_key:
                raise ValueError(
                    "testnet=true 且 extra_data_from_mainnet=true 时，必须配置 "
                    "mainnet_api_key / mainnet_secret_key（正式网密钥，仅拉取行情；"
                    "交易仍用 api_key/secret_key 连测试网）。"
                    "若暂无正式网密钥，可设 extra_data_from_mainnet: false"
                )

    def _find_config_file(self) -> str | None:
        """自动查找 config.yaml"""
        candidates = [
            Path(__file__).parent / "config.yaml",
            Path.cwd() / "binance" / "config.yaml",
            Path.cwd() / "config.yaml",
        ]
        for p in candidates:
            if p.exists():
                return str(p)
        return None

    def _apply_binance_env_overrides(self) -> None:
        """
        非空环境变量覆盖已从文件或 _load_from_env 读入的值。
        便于密钥只放在 ``web/.env`` / 根 ``.env``，结构仍用 ``config.yaml``。
        """
        k = os.getenv("BINANCE_API_KEY", "").strip()
        if k:
            self.api_key = k
        s = os.getenv("BINANCE_SECRET_KEY", "").strip()
        if s:
            self.secret_key = s
        tn = os.getenv("BINANCE_TESTNET", "").strip().lower()
        if tn in ("1", "true", "yes", "on"):
            self.testnet = True
        elif tn in ("0", "false", "no", "off"):
            self.testnet = False
        edm = os.getenv("BINANCE_EXTRA_DATA_MAINNET", "").strip().lower()
        if edm in ("1", "true", "yes", "on"):
            self.extra_data_from_mainnet = True
        elif edm in ("0", "false", "no", "off"):
            self.extra_data_from_mainnet = False
        mk = os.getenv("BINANCE_MAINNET_API_KEY", "").strip()
        if mk:
            self.mainnet_api_key = mk
        ms = os.getenv("BINANCE_MAINNET_SECRET_KEY", "").strip()
        if ms:
            self.mainnet_secret_key = ms
        dp = os.getenv("BINANCE_DUAL_POSITION", "").strip().lower()
        if dp in ("1", "true", "yes", "on"):
            self.dual_position_mode = True
        elif dp in ("0", "false", "no", "off"):
            self.dual_position_mode = False

    def _load_from_env(self):
        self.api_key = os.getenv("BINANCE_API_KEY", "")
        self.secret_key = os.getenv("BINANCE_SECRET_KEY", "")
        self.testnet = os.getenv("BINANCE_TESTNET", "true").lower() == "true"
        self.extra_data_from_mainnet = (
            os.getenv("BINANCE_EXTRA_DATA_MAINNET", "true").lower() == "true"
        )
        self.mainnet_api_key = os.getenv("BINANCE_MAINNET_API_KEY", "")
        self.mainnet_secret_key = os.getenv("BINANCE_MAINNET_SECRET_KEY", "")
        self.dual_position_mode = (
            os.getenv("BINANCE_DUAL_POSITION", "false").lower() == "true"
        )

    def _load_from_file(self, config_file: str):
        with open(config_file, encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
        binance = cfg.get("binance", cfg)
        self.api_key = binance.get("api_key", "")
        self.secret_key = binance.get("secret_key", "")
        self.testnet = binance.get("testnet", True)
        self.extra_data_from_mainnet = binance.get("extra_data_from_mainnet", True)
        self.mainnet_api_key = binance.get("mainnet_api_key", "")
        self.mainnet_secret_key = binance.get("mainnet_secret_key", "")
        self.dual_position_mode = bool(binance.get("dual_position_mode", False))

    @property
    def rest_url(self) -> str:
        return self.TESTNET_REST_URL if self.testnet else self.LIVE_REST_URL

    @property
    def ws_url(self) -> str:
        return self.TESTNET_WS_URL if self.testnet else self.LIVE_WS_URL

    def to_dict(self) -> dict[str, Any]:
        return {
            "api_key": self.api_key,
            "secret_key": self.secret_key,
            "testnet": self.testnet,
            "extra_data_from_mainnet": getattr(
                self, "extra_data_from_mainnet", True,
            ),
            "mainnet_api_key": getattr(self, "mainnet_api_key", ""),
            "mainnet_secret_key": getattr(self, "mainnet_secret_key", ""),
        }
