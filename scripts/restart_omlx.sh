#!/usr/bin/env bash
# 训练 fuse 后让 oMLX 重新扫描模型（优先热重载，不退出菜单栏应用）。
#
# 1) Python requests 调 /admin/auto-login + POST /admin/api/reload（比 curl 更稳）
# 2) 失败则 curl 再试（POST 带 Content-Type 与空 JSON）
# 3) brew services restart omlx
# 4) OMLX_FALLBACK_QUIT_APP=1 时才退出 .app
#
# 环境变量：OMLX_ORIGIN、OMLX_BASE_URL、OMLX_API_KEY（须为主密钥）
# 若未 export：自动从 binance/config.yaml 的 llm: 段加载（与 main.py 一致）

set -u
ROOT="/Volumes/TRANSCEND/works/objects/py/trading"
OMLX_APP_NAME="${OMLX_APP_NAME:-oMLX}"
CFG="${ROOT}/binance/config.yaml"

log() {
  echo "[restart_omlx $(date -u +"%Y-%m-%dT%H:%M:%SZ")] $*"
}

# 手动执行本脚本时通常没有 OMLX_API_KEY，从 YAML 注入
if [[ -f "$CFG" ]] && [[ -z "${OMLX_API_KEY:-}" || -z "${OMLX_BASE_URL:-}" ]]; then
  eval "$(ROOT="$ROOT" CFG="$CFG" python3 -c '
import os, shlex, sys
root, cfg = os.environ["ROOT"], os.environ["CFG"]
sys.path.insert(0, root)
from llm.settings import load_llm_section
load_llm_section(cfg)
for k in ("OMLX_BASE_URL", "OMLX_ORIGIN", "OMLX_API_KEY", "OMLX_MODEL"):
    v = os.environ.get(k)
    if v:
        print("export " + k + "=" + shlex.quote(v))
')"
fi

ORIGIN="${OMLX_ORIGIN:-}"
if [[ -z "$ORIGIN" ]]; then
  BU="${OMLX_BASE_URL:-http://127.0.0.1:8003/v1}"
  BU="${BU%/}"
  if [[ "$BU" == */v1 ]]; then
    ORIGIN="${BU%/v1}"
  else
    ORIGIN="$BU"
  fi
fi

export OMLX_ORIGIN="$ORIGIN"
KEY="${OMLX_API_KEY:-}"

reload_via_python() {
  if ! command -v python3 >/dev/null 2>&1; then
    return 1
  fi
  local out rc
  out=$(python3 "${ROOT}/scripts/omlx_admin_reload.py" 2>&1)
  rc=$?
  if [[ "$rc" -eq 0 ]]; then
    log "$out"
    return 0
  fi
  log "Python 热重载失败: $out"
  return 1
}

reload_via_curl() {
  [[ -z "$KEY" ]] && return 1
  local jar rc1 rc2
  jar=$(mktemp /tmp/omlx_reload.XXXXXX)

  set +e
  # 不跟 -L：先拿 302 上的 Set-Cookie，避免部分 curl 版本 Cookie 异常
  rc1=$(curl -sS -o /dev/null -w "%{http_code}" -c "$jar" -G "${ORIGIN}/admin/auto-login" \
    --data-urlencode "key=${KEY}" \
    --data-urlencode "redirect=/admin/dashboard" 2>/dev/null)
  rc2=$(curl -sS -o /dev/null -w "%{http_code}" -b "$jar" \
    -X POST "${ORIGIN}/admin/api/reload" \
    -H "Content-Type: application/json" \
    -d "{}" 2>/dev/null)
  set -e
  rm -f "$jar"

  if [[ "$rc2" == "200" ]]; then
    log "已通过 curl ${ORIGIN}/admin/api/reload 热重载"
    return 0
  fi
  log "curl 热重载失败 (auto-login HTTP ${rc1}, reload HTTP ${rc2})"
  return 1
}

if reload_via_python || reload_via_curl; then
  exit 0
fi

if command -v brew >/dev/null 2>&1; then
  set +e
  out=$(brew services restart omlx 2>&1)
  rc=$?
  set -e
  if [[ "$rc" -eq 0 ]]; then
    log "brew services restart omlx 成功（整服务重启）"
    echo "$out"
    exit 0
  fi
fi

if [[ "${OMLX_FALLBACK_QUIT_APP:-0}" == "1" ]]; then
  APP_PATH="/Applications/${OMLX_APP_NAME}.app"
  if [[ -d "$APP_PATH" ]]; then
    osascript -e "tell application \"${OMLX_APP_NAME}\" to quit" 2>/dev/null || true
    sleep 2
    open -a "$OMLX_APP_NAME" 2>/dev/null || open "$APP_PATH"
    log "已按 OMLX_FALLBACK_QUIT_APP=1 退出并重新打开 ${APP_PATH}"
    exit 0
  fi
fi

log "未能热重载。请检查: (1) 菜单栏 Start Server (2) OMLX_ORIGIN=${ORIGIN} 可访问 (3) omlx_api_key 与 oMLX 主密钥一致"
log "调试: OMLX_ORIGIN=${ORIGIN} OMLX_API_KEY=*** python3 ${ROOT}/scripts/omlx_admin_reload.py"
exit 0
