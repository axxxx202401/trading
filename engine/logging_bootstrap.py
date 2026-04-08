"""控制台与 binance.fapi 细日志初始化；须在导入业务模块前对仓库根目录调用 ``setup_project_logging``。"""
from __future__ import annotations

import logging
import os
import sys

_MAIN_LOGGER_NAME = "main"
_fapi_trace_path: str | None = None


def get_main_logger() -> logging.Logger:
    return logging.getLogger(_MAIN_LOGGER_NAME)


def get_fapi_trace_path() -> str:
    if _fapi_trace_path is None:
        raise RuntimeError("setup_project_logging 尚未调用")
    return _fapi_trace_path


def setup_project_logging(project_root: str) -> str:
    """配置根 logger 与 FAPI 追踪文件。返回 ``data/fapi_trace.log`` 绝对路径。可重复调用（已初始化则直接返回）。"""
    global _fapi_trace_path
    if _fapi_trace_path is not None:
        return _fapi_trace_path
    os.makedirs(os.path.join(project_root, "data"), exist_ok=True)
    log_path = os.path.join(project_root, "trading.log")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(log_path, encoding="utf-8"),
        ],
    )
    data_dir = os.path.join(project_root, "data")
    path = os.path.join(data_dir, "fapi_trace.log")
    fapi_handler = logging.FileHandler(path, encoding="utf-8")
    fapi_handler.setLevel(logging.INFO)
    fapi_handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"),
    )
    lg_fapi = logging.getLogger("binance.fapi")
    lg_fapi.addHandler(fapi_handler)
    lg_fapi.setLevel(logging.INFO)
    lg_fapi.propagate = False
    _fapi_trace_path = path
    return path
