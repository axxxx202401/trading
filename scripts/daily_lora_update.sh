#!/usr/bin/env bash
# 每日一次：合并自动样本 → LoRA 训练 → fuse（供 oMLX 指向 fused_model）
#
# 默认：仅当 train_auto_append.jsonl 有新行时才训练（省时间）。
# 开关统一见 binance/config.yaml → llm.lora_automation；环境变量可临时覆盖。
#
# 依赖：pip install "mlx-lm[train]" pyyaml
# 定时：macOS 见 scripts/com.trading.daily-lora.plist.example

set -euo pipefail

ROOT="/Volumes/TRANSCEND/works/objects/py/trading"
AUTO="${ROOT}/data/lora/train_auto_append.jsonl"
LOG="${ROOT}/data/lora/daily_lora_update.log"
mkdir -p "${ROOT}/data/lora"

exec >>"$LOG" 2>&1

# shellcheck source=/dev/null
source "${ROOT}/scripts/load_lora_automation_env.sh"

echo "======== $(date -u +"%Y-%m-%dT%H:%M:%SZ") daily_lora_update 开始 ========"

NEW_LINES=0
if [[ -f "$AUTO" && -s "$AUTO" ]]; then
  NEW_LINES=$(wc -l <"$AUTO" | tr -d " ")
fi

bash "${ROOT}/scripts/merge_auto_lora_samples.sh"

if [[ "${DAILY_LORA_FORCE:-0}" != "1" ]] && [[ "${NEW_LINES}" -eq 0 ]]; then
  echo "$(date -u +"%Y-%m-%dT%H:%M:%SZ") 无新样本（merge 前 append 为空），跳过 LoRA / fuse"
  echo "======== $(date -u +"%Y-%m-%dT%H:%M:%SZ") 结束（跳过）========"
  exit 0
fi

export MODEL="${MODEL:-mlx-community/Qwen3-4B-Instruct-2507-4bit}"
echo "$(date -u +"%Y-%m-%dT%H:%M:%SZ") 调用 lora_train.example.sh …"
bash "${ROOT}/scripts/lora_train.example.sh"
echo "$(date -u +"%Y-%m-%dT%H:%M:%SZ") 调用 lora_fuse.example.sh …"
bash "${ROOT}/scripts/lora_fuse.example.sh"

echo "$(date -u +"%Y-%m-%dT%H:%M:%SZ") LoRA 训练与 fuse 已完成: ${ROOT}/data/lora/fused_model"

if [[ "${OMLX_RESTART_AFTER_TRAIN:-1}" == "1" ]]; then
  echo "$(date -u +"%Y-%m-%dT%H:%M:%SZ") 正在触发 oMLX 热重载 …"
  # 定时任务无登录环境时从 config 注入 OMLX_*（与 main.py 一致）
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
  bash "${ROOT}/scripts/restart_omlx.sh" || true
else
  echo "$(date -u +"%Y-%m-%dT%H:%M:%SZ") 已设置 OMLX_RESTART_AFTER_TRAIN=0，跳过重启；请手动重载 oMLX"
fi

echo "======== $(date -u +"%Y-%m-%dT%H:%M:%SZ") daily_lora_update 结束 ========"
