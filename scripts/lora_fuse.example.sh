#!/usr/bin/env bash
# 将 LoRA adapter 与基座合并 → data/lora/fused_model，供 oMLX 加载
# 需已安装: pip install "mlx-lm[train]"
#
# 谁在用本脚本:
#   - scripts/daily_lora_update.sh（训练成功后自动调用）
#   - scripts/run_lora_pipeline.sh（手动一键）
#   - 也可: bash scripts/lora_fuse.example.sh（须先跑过 lora_train）

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DATA="${ROOT}/data/lora"
ADAPTER="${DATA}/adapters"
OUT="${DATA}/fused_model"

MODEL="${MODEL:-mlx-community/Qwen3-4B-Instruct-2507-4bit}"

mkdir -p "${OUT}"

# 与 lora_train.example.sh 相同：export MLX_PYTHON=.../python 时使用该解释器
if [[ -n "${MLX_PYTHON:-}" ]]; then
  "${MLX_PYTHON}" -m mlx_lm.fuse \
    --model "${MODEL}" \
    --adapter-path "${ADAPTER}" \
    --save-path "${OUT}"
else
  mlx_lm.fuse \
    --model "${MODEL}" \
    --adapter-path "${ADAPTER}" \
    --save-path "${OUT}"
fi

echo "合并模型目录: ${OUT}"
echo "在 oMLX 中指向该目录后即可作为本地 API 模型使用: https://omlx.ai/"
