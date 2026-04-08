#!/usr/bin/env bash
# 每日定时：合并样本 → LoRA 训练 → fuse → 热重载 oMLX → Telegram 汇报
# 设计为 launchd/cron 在凌晨 3:00 调用；与 run_lora_pipeline 逻辑一致并带通知。
#
# 开关见 binance/config.yaml → llm.lora_automation（本脚本启动时会 source 加载为环境变量）。
#
# launchd 示例见: scripts/com.trading.nightly-lora.plist.example

set -euo pipefail

ROOT="/Volumes/TRANSCEND/works/objects/py/trading"
AUTO="${ROOT}/data/lora/train_auto_append.jsonl"
LOG="${ROOT}/data/lora/nightly_lora_pipeline.log"
mkdir -p "${ROOT}/data/lora"

exec >>"$LOG" 2>&1

# shellcheck source=/dev/null
source "${ROOT}/scripts/load_lora_automation_env.sh"

echo "======== $(date -u +"%Y-%m-%dT%H:%M:%SZ") nightly_lora_pipeline 开始 ========"

_notify() {
  if [[ "${NIGHTLY_LORA_NOTIFY:-1}" != "1" ]]; then
    return 0
  fi
  local msg="$1"
  python3 "${ROOT}/scripts/send_lora_telegram.py" "$msg" || true
}

NEW_LINES=0
if [[ -f "$AUTO" && -s "$AUTO" ]]; then
  NEW_LINES=$(wc -l <"$AUTO" | tr -d " ")
fi

bash "${ROOT}/scripts/merge_auto_lora_samples.sh"

if [[ "${DAILY_LORA_FORCE:-0}" != "1" ]] && [[ "${NEW_LINES}" -eq 0 ]]; then
  echo "$(date -u +"%Y-%m-%dT%H:%M:%SZ") 无新样本（merge 前 train_auto_append 为空），跳过训练/fuse"
  _notify "【LoRA 定时】$(date -u +"%Y-%m-%d %H:%M") UTC 无新样本，已跳过训练与模型合并。若需每日重训请在 config.yaml 设 llm.lora_automation.force_train_without_new_samples: true"
  echo "======== $(date -u +"%Y-%m-%dT%H:%M:%SZ") 结束（跳过）========"
  exit 0
fi

export MODEL="${MODEL:-mlx-community/Qwen3-4B-Instruct-2507-4bit}"
set +e
bash "${ROOT}/scripts/lora_train.example.sh"
RC_TRAIN=$?
bash "${ROOT}/scripts/lora_fuse.example.sh"
RC_FUSE=$?
set -e

if [[ "$RC_TRAIN" -ne 0 ]] || [[ "$RC_FUSE" -ne 0 ]]; then
  echo "$(date -u +"%Y-%m-%dT%H:%M:%SZ") 失败 train=$RC_TRAIN fuse=$RC_FUSE"
  _notify "【LoRA 定时】训练或 fuse 失败（train退出码=${RC_TRAIN} fuse=${RC_FUSE}）。请查: ${LOG}"
  exit 1
fi

echo "$(date -u +"%Y-%m-%dT%H:%M:%SZ") LoRA + fuse 已完成 → ${ROOT}/data/lora/fused_model"

RELOAD_MSG="已跳过重载"
if [[ "${OMLX_RESTART_AFTER_TRAIN:-1}" == "1" ]]; then
  CFG="${ROOT}/binance/config.yaml"
  if [[ -f "$CFG" ]]; then
    eval "$(python3 -c "
import os, shlex, sys
sys.path.insert(0, '${ROOT}')
from llm.settings import load_llm_section
load_llm_section('${CFG}')
for k in ('OMLX_BASE_URL', 'OMLX_ORIGIN', 'OMLX_API_KEY', 'OMLX_MODEL'):
    v = os.environ.get(k)
    if v:
        print(f'export {k}=' + shlex.quote(v))
")"
  fi
  if bash "${ROOT}/scripts/restart_omlx.sh"; then
    RELOAD_MSG="oMLX 已热重载"
  else
    RELOAD_MSG="oMLX 热重载失败（请手动刷新模型）"
  fi
else
  echo "$(date -u +"%Y-%m-%dT%H:%M:%SZ") OMLX_RESTART_AFTER_TRAIN=0，跳过重载"
fi

_notify "【LoRA 定时】成功：已训练并合并 fused_model。${RELOAD_MSG}。$(date -u +"%Y-%m-%d %H:%M UTC")"

echo "======== $(date -u +"%Y-%m-%dT%H:%M:%SZ") nightly_lora_pipeline 结束 ========"
exit 0
