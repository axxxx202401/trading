#!/usr/bin/env bash
# 项目唯一推荐的启动方式：Web 控制台（FastAPI + 静态前端）与内嵌交易机器人同进程。
# 配置见仓库 web/.env
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [[ -f "${ROOT}/.venv/bin/activate" ]]; then
  # shellcheck source=/dev/null
  source "${ROOT}/.venv/bin/activate"
fi

export PYTHONPATH="${ROOT}${PYTHONPATH:+:${PYTHONPATH}}"

# 与 Web 同进程启动内嵌机器人（可在 web/.env 设 TRADING_BOT_AUTOSTART=false 关闭）
export TRADING_BOT_AUTOSTART="${TRADING_BOT_AUTOSTART:-true}"

exec python main.py
