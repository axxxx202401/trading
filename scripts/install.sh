#!/usr/bin/env bash
# 一键安装：Python venv + pip 依赖 + 前端 npm ci & build（需本机已装 Python 3.10+、Node/npm）
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

need_cmd() {
  if ! command -v "$1" &>/dev/null; then
    echo "错误: 未找到「$1」，请先安装后再运行本脚本。" >&2
    exit 1
  fi
}

need_cmd python3
if ! python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
  echo "错误: 需要 Python 3.10 或更高版本（当前: $(python3 -V 2>&1)）" >&2
  exit 1
fi

need_cmd npm

echo "==> Python venv: ${ROOT}/.venv"
if [[ ! -d "${ROOT}/.venv" ]]; then
  python3 -m venv "${ROOT}/.venv"
fi
# shellcheck source=/dev/null
source "${ROOT}/.venv/bin/activate"

echo "==> pip install -r requirements-dev.txt"
pip install -U pip
pip install -r "${ROOT}/requirements-dev.txt"

if [[ -f "${ROOT}/web/frontend/package-lock.json" ]]; then
  echo "==> 前端 npm ci && npm run build（生成 web/frontend/dist，控制台首页需要）"
  (cd "${ROOT}/web/frontend" && npm ci && npm run build)
else
  echo "警告: 未找到 web/frontend/package-lock.json，跳过前端构建。" >&2
fi

# 首次克隆：若无配置文件则从 example 复制（不覆盖已有文件）
if [[ ! -f "${ROOT}/web/.env" && -f "${ROOT}/web/.env.example" ]]; then
  cp "${ROOT}/web/.env.example" "${ROOT}/web/.env"
  echo ""
  echo "[提示] 已创建 web/.env，请编辑 DATABASE_URL、WEB_PANEL_SECRET 等。"
fi
if [[ ! -f "${ROOT}/binance/config.yaml" && -f "${ROOT}/binance/config.yaml.example" ]]; then
  cp "${ROOT}/binance/config.yaml.example" "${ROOT}/binance/config.yaml"
  echo "[提示] 已创建 binance/config.yaml，请填写密钥或改用 web/.env 中 BINANCE_*（见 docs/CONFIGURATION.md）。"
fi

echo ""
echo "安装完成。本机还需：PostgreSQL（DATABASE_URL），Redis 可选。"
echo "启动: bash ${ROOT}/scripts/start_web.sh"
echo "说明: ${ROOT}/docs/INSTALL.md"
