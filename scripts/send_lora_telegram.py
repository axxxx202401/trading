#!/usr/bin/env python3
"""
从 binance/config.yaml 读取 Telegram，发送一条文本（LoRA 定时等脚本用）。

用法:
  python3 scripts/send_lora_telegram.py "第一行内容"
  echo "多行" | python3 scripts/send_lora_telegram.py --stdin

未启用 telegram 或发送失败时进程仍 exit 0（避免 cron 反复报错），失败信息打 stderr。
"""

from __future__ import annotations

import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main() -> int:
    if "--stdin" in sys.argv:
        text = sys.stdin.read()
        sys.argv = [a for a in sys.argv if a != "--stdin"]
    else:
        text = " ".join(sys.argv[1:]).strip()
    text = (text or "").strip()
    if not text:
        print("send_lora_telegram: 无内容", file=sys.stderr)
        return 0

    sys.path.insert(0, _ROOT)
    from engine.telegram_notifier import load_telegram_notifier

    cfg = os.path.join(_ROOT, "binance", "config.yaml")
    tg = load_telegram_notifier(cfg if os.path.isfile(cfg) else None)
    if not tg.enabled:
        print("send_lora_telegram: Telegram 未启用，跳过", file=sys.stderr)
        return 0
    ok = tg.send(text)
    if not ok:
        print("send_lora_telegram: 发送失败", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
