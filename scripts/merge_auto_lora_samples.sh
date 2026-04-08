#!/usr/bin/env bash
# 将机器人自动追加的样本并入主训练集，便于跑 lora_train.example.sh
# 用法: bash /Volumes/TRANSCEND/works/objects/py/trading/scripts/merge_auto_lora_samples.sh

set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
AUTO="${ROOT}/data/lora/train_auto_append.jsonl"
MAIN="${ROOT}/data/lora/train.jsonl"
mkdir -p "${ROOT}/data/lora"
[[ -f "$MAIN" ]] || touch "$MAIN"

if [[ ! -f "$AUTO" ]] || [[ ! -s "$AUTO" ]]; then
  echo "无追加文件或为空: $AUTO"
  exit 0
fi

n=$(wc -l < "$AUTO" | tr -d " ")
cp -f "$MAIN" "${MAIN}.bak.$(date -u +%Y%m%dT%H%M%SZ)"
cat "$AUTO" >> "$MAIN"
: > "$AUTO"
echo "已合并 ${n} 行到 train.jsonl（train_auto_append.jsonl 已清空）。主集备份: ${MAIN}.bak.*"
