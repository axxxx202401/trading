#!/usr/bin/env python3
"""
演示：本机 oMLX 已启动时，根据「引擎信号」请求中文说明（单行 JSON）。
使用前：export OMLX_BASE_URL=http://127.0.0.1:8000/v1
       export OMLX_MODEL=<oMLX 中显示的模型名>

运行（在项目根目录）:
  python3 /Volumes/TRANSCEND/works/objects/py/trading/examples/omlx_explain_signal.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from llm.omlx_client import explain_engine_signal


def main() -> None:
    # as_of_iso 不传则自动使用当前 UTC；需北京时间可在外部传入 isoformat
    text = explain_engine_signal(
        symbol="BTCUSDT",
        engine_signal="LONG",
        score=2.4,
        snapshot={
            "price": 68500.0,
            "interval": "4h",
            "funding_rate": 0.0001,
            "regime": "trend_up",
        },
    )
    print(text)
    try:
        obj = json.loads(text.strip())
        print("\n[解析 OK]", json.dumps(obj, ensure_ascii=False, indent=2))
    except json.JSONDecodeError as e:
        print("\n[解析失败] 模型未输出纯 JSON 时属正常，可加强训练或降低 temperature：", e)


if __name__ == "__main__":
    main()
