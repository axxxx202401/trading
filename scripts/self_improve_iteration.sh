#!/usr/bin/env bash
# 自我迭代数据闭环（人工审阅后训练）：PG 平仓导出 → 与行情快照对齐 → 生成监督 JSONL → 提示合并/训练
#
# 前置:
#   - 主程序曾开启 llm.market_context_log，且已有 data/lora/market_strategy_context.jsonl
#   - DATABASE_URL（读 PG）
#   - 训练依赖: pip install "mlx-lm[train]"，见 scripts/run_lora_pipeline.sh
#
# 用法:
#   bash /Volumes/TRANSCEND/works/objects/py/trading/scripts/self_improve_iteration.sh
#   DAYS=30 bash ...   # 仅导出近 30 天平仓参与对齐

set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT}"
export PYTHONPATH="${ROOT}${PYTHONPATH:+:${PYTHONPATH}}"

DAYS="${DAYS:-90}"
CLOSES="${ROOT}/data/lora/pg_closes_export.ndjson"
CTX="${ROOT}/data/lora/market_strategy_context.jsonl"
MERGED="${ROOT}/data/lora/merged_context_supervised.jsonl"

echo "[1/3] 从 PostgreSQL 导出平仓 NDJSON …"
python3 "${ROOT}/scripts/prepare_llm_dataset_from_pg.py" --days "${DAYS}" --out "${CLOSES}"

echo "[2/3] 与快照对齐并生成 chat 样本 …"
python3 "${ROOT}/scripts/merge_context_to_training_pairs.py" \
  --context "${CTX}" \
  --closes "${CLOSES}" \
  --out "${MERGED}" \
  --window-sec 7200

echo "[3/3] 完成。请审阅: ${MERGED}"
echo ""
echo "若行数为 0：检查是否已启用 market_context_log 并运行足够长时间以产生快照文件。"
echo "审阅通过后追加到学习队列并合并主训练集（二选一）："
echo "  cat ${MERGED} >> ${ROOT}/data/lora/train_auto_append.jsonl"
echo "  或 CONFIRM_APPEND=1 python3 ${ROOT}/scripts/merge_context_to_training_pairs.py --from-pg --days ${DAYS} --append-to-auto --out ${MERGED}"
echo "然后:"
echo "  MERGE_ONLY=1 bash ${ROOT}/scripts/run_lora_pipeline.sh   # 仅并入 train.jsonl"
echo "  bash ${ROOT}/scripts/run_lora_pipeline.sh                # 并入 + LoRA 训练 + fuse"
