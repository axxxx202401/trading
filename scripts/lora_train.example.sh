#!/usr/bin/env bash
# 本机 LoRA 训练（需已安装: pip install "mlx-lm[train]"）
#
# 谁在用本脚本:
#   - scripts/daily_lora_update.sh（每日定时，merge 样本后自动调用）
#   - scripts/run_lora_pipeline.sh（手动一键 train+fuse）
#   - 也可直接: bash scripts/lora_train.example.sh
#
# 数据: data/lora/train.jsonl（可先运行 merge_auto_lora_samples.sh 把 train_auto_append 并入）
#
# 若 `mlx_lm.lora` 报 metallib / mlx.core 错误：须在本机 Apple Silicon 上使用可用的 MLX。
# 可指定解释器（推荐 Python 3.11/3.12 独立 venv，避免 conda base + 3.13 与 MLX 不兼容）：
#   export MLX_PYTHON=/path/to/.venv/bin/python
#   bash scripts/lora_train.example.sh

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DATA="${ROOT}/data/lora"
ADAPTER="${DATA}/adapters"
TRAIN="${DATA}/train.jsonl"

# 默认：Qwen3-4B-Instruct（与本机 oMLX/mlx-lm 常用配置一致）；可 export MODEL=本地路径覆盖
MODEL="${MODEL:-mlx-community/Qwen3-4B-Instruct-2507-4bit}"

mkdir -p "${DATA}" "${ADAPTER}"

if [[ ! -f "${TRAIN}" ]] || [[ ! -s "${TRAIN}" ]]; then
  echo "错误: ${TRAIN} 不存在或为空。" >&2
  echo "请先: bash ${ROOT}/scripts/merge_auto_lora_samples.sh" >&2
  echo "或手动准备 chat 格式样本到 train.jsonl（见 docs/LLM_LOCAL.md）。" >&2
  exit 1
fi

if [[ -n "${MLX_PYTHON:-}" ]]; then
  "${MLX_PYTHON}" -m mlx_lm.lora \
    --model "${MODEL}" \
    --train \
    --data "${DATA}" \
    --adapter-path "${ADAPTER}" \
    --mask-prompt \
    --iters "${ITERS:-400}" \
    --batch-size "${BATCH_SIZE:-1}" \
    --num-layers "${NUM_LAYERS:-8}" \
    --grad-checkpoint
else
  mlx_lm.lora \
    --model "${MODEL}" \
    --train \
    --data "${DATA}" \
    --adapter-path "${ADAPTER}" \
    --mask-prompt \
    --iters "${ITERS:-400}" \
    --batch-size "${BATCH_SIZE:-1}" \
    --num-layers "${NUM_LAYERS:-8}" \
    --grad-checkpoint
fi

echo "Adapter 已写入: ${ADAPTER}"
echo "下一步: bash ${ROOT}/scripts/lora_fuse.example.sh（需设置与上面相同的 MODEL）"
