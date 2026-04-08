#!/usr/bin/env bash
# 手动一键：合并 train_auto_append → LoRA 训练 → fuse（内部即 lora_train + lora_fuse）
#
# 与每日定时 daily_lora_update.sh 使用同一套训练/合并脚本，便于本地调试。
#
# 用法:
#   bash scripts/run_lora_pipeline.sh              # 先 merge 再 train+fuse
#   bash scripts/run_lora_pipeline.sh --no-merge   # 不合并，直接对当前 train.jsonl 训练
#   MERGE_ONLY=1 bash scripts/run_lora_pipeline.sh # 只合并 auto 样本到 train.jsonl，不训练
#
# 依赖: pip install "mlx-lm[train]"
# 环境: MODEL / ITERS / BATCH_SIZE / NUM_LAYERS 与 lora_train.example.sh 相同

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT}"

DO_MERGE=1
MERGE_ONLY="${MERGE_ONLY:-0}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --no-merge) DO_MERGE=0 ;;
    -h|--help)
      grep '^#' "$0" | head -20 | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *)
      echo "未知参数: $1" >&2
      exit 1
      ;;
  esac
  shift
done

if [[ "${DO_MERGE}" -eq 1 ]]; then
  echo "[run_lora_pipeline] 执行 merge_auto_lora_samples.sh …"
  bash "${ROOT}/scripts/merge_auto_lora_samples.sh"
fi

if [[ "${MERGE_ONLY}" == "1" ]]; then
  echo "[run_lora_pipeline] MERGE_ONLY=1，跳过训练与 fuse"
  exit 0
fi

echo "[run_lora_pipeline] 执行 lora_train.example.sh …"
bash "${ROOT}/scripts/lora_train.example.sh"

echo "[run_lora_pipeline] 执行 lora_fuse.example.sh …"
bash "${ROOT}/scripts/lora_fuse.example.sh"

echo "[run_lora_pipeline] 完成。合并模型目录: ${ROOT}/data/lora/fused_model"
echo "[run_lora_pipeline] oMLX 加载该目录或符号链接后重启/热重载 API。"
