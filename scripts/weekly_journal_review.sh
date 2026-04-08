#!/usr/bin/env bash
# P0-3：周度复盘入口 — 从 PostgreSQL 读流水并打印策略/原因等汇总（可传参透传给 analyze_journal.py）
#
# 用法:
#   bash /Volumes/TRANSCEND/works/objects/py/trading/scripts/weekly_journal_review.sh
#   bash .../weekly_journal_review.sh --by-reason
#
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT}"
export PYTHONPATH="${ROOT}${PYTHONPATH:+:${PYTHONPATH}}"
exec python3 "${ROOT}/examples/analyze_journal.py" "$@"
