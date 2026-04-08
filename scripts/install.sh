#!/usr/bin/env bash
# 本项目依赖安装（非第三方 Agent 安装器）
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [[ ! -d "${ROOT}/.venv" ]]; then
  python3 -m venv "${ROOT}/.venv"
fi
# shellcheck source=/dev/null
source "${ROOT}/.venv/bin/activate"

pip install -U pip
pip install -r "${ROOT}/requirements-dev.txt"

if [[ -f "${ROOT}/web/frontend/package-lock.json" ]]; then
  (cd "${ROOT}/web/frontend" && npm ci)
fi

echo ""
echo "下一步："
echo "  cp web/.env.example web/.env"
echo "  cp binance/config.yaml.example binance/config.yaml"
echo "启动： bash scripts/start_web.sh"
echo "说明： docs/CONFIGURATION.md"
