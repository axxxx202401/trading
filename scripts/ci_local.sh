#!/usr/bin/env bash
# 本地 CI：依赖检查、pytest、前端 build。提交前可运行。
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT}"

echo "==> check_env.py"
python3 "${ROOT}/scripts/check_env.py" || true

echo "==> ruff"
python3 -m ruff check "${ROOT}"

echo "==> pytest"
if [[ -d "${ROOT}/tests" ]]; then
  python3 -m pytest "${ROOT}/tests" -q
else
  echo "(无 tests/ 目录，跳过)"
fi

echo "==> frontend lint, typecheck & build"
cd "${ROOT}/web/frontend"
npm run lint:check
npm run typecheck
npm run build

echo "==> ci_local 完成"
