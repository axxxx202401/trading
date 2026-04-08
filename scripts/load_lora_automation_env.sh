#!/usr/bin/env bash
# 从 binance/config.yaml → llm.lora_automation 导出 DAILY_LORA_FORCE / OMLX_RESTART_AFTER_TRAIN / NIGHTLY_LORA_NOTIFY
# 若变量已在环境中存在则不覆盖。
# 用法: ROOT=项目根 source scripts/load_lora_automation_env.sh

: "${ROOT:?ROOT 未设置}"

eval "$(
  ROOT="$ROOT" python3 -c '
import os, shlex, sys
import yaml

root = os.environ["ROOT"]
path = os.path.join(root, "binance", "config.yaml")
la = {}
try:
    with open(path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f) or {}
    la = (cfg.get("llm") or {}).get("lora_automation") or {}
    if not isinstance(la, dict):
        la = {}
except Exception as e:
    print(f"# load_lora_automation: {e}", file=sys.stderr)

def b(x):
    return "1" if x else "0"

force = bool(la.get("force_train_without_new_samples", False))
restart = la.get("omlx_restart_after_train")
if restart is None:
    restart = True
else:
    restart = bool(restart)
notify = la.get("notify_telegram")
if notify is None:
    notify = True
else:
    notify = bool(notify)

for key, val in (
    ("DAILY_LORA_FORCE", b(force)),
    ("OMLX_RESTART_AFTER_TRAIN", b(restart)),
    ("NIGHTLY_LORA_NOTIFY", b(notify)),
):
    if key in os.environ:
        print(f"# {key} 已存在于环境，不覆盖", file=sys.stderr)
        continue
    print(f"export {key}={shlex.quote(val)}")
'
)"
