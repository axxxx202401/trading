#!/bin/bash

set -e

# Agency Agents — Interactive Installer
# agencyagents.dev

REPO="https://github.com/salmandev/agency-agents"
INSTALL_DIR="$HOME/agency-agents"

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
PURPLE='\033[0;35m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m'

echo ""
echo -e "${PURPLE}${BOLD}"
echo "  ╔═══════════════════════════════════════╗"
echo "  ║        🎭 Agency Agents               ║"
echo "  ║   144 role-based AI agent personas    ║"
echo "  ║        agencyagents.dev               ║"
echo "  ╚═══════════════════════════════════════╝"
echo -e "${NC}"
echo ""

# ── Check dependencies ──────────────────────────────────────────────
check_dep() {
  if ! command -v "$1" &> /dev/null; then
    echo -e "${RED}✗ $1 is required but not installed.${NC}"
    exit 1
  fi
}

check_dep git
check_dep curl

# ── Detect installed tools ───────────────────────────────────────────
echo -e "${CYAN}Checking for supported tools on your machine...${NC}"
echo ""

DETECTED=()

[ -d "$HOME/.claude/agents" ] || [ -f "$HOME/.claude/claude.json" ]                          && DETECTED+=("claude-code")
[ -d "$HOME/.config/cursor" ] || [ -d "$HOME/Library/Application Support/Cursor" ]           && DETECTED+=("cursor")
[ -d "$HOME/.codeium/windsurf" ] || [ -d "$HOME/Library/Application Support/Windsurf" ]      && DETECTED+=("windsurf")
[ -d "$HOME/.github/copilot" ] || [ -d "$HOME/.copilot/agents" ] || command -v gh &>/dev/null && DETECTED+=("copilot")
command -v aider &>/dev/null                                                                   && DETECTED+=("aider")
[ -d "$HOME/.qwen/agents" ]                                                                    && DETECTED+=("qwen")

if [ ${#DETECTED[@]} -gt 0 ]; then
  echo -e "${GREEN}✓ Detected tools:${NC}"
  for tool in "${DETECTED[@]}"; do
    echo -e "  ${GREEN}•${NC} $tool"
  done
else
  echo -e "${YELLOW}⚠ No tools auto-detected. Will install for all available tools.${NC}"
fi

echo ""

# ── Clone or update repo ─────────────────────────────────────────────
if [ -d "$INSTALL_DIR/.git" ]; then
  echo -e "${CYAN}Updating existing agency-agents repo...${NC}"
  cd "$INSTALL_DIR"
  git pull --quiet origin main
  echo -e "${GREEN}✓ Updated to latest agents${NC}"
else
  echo -e "${CYAN}Cloning agency-agents repo...${NC}"
  git clone --quiet "$REPO" "$INSTALL_DIR"
  echo -e "${GREEN}✓ Cloned to $INSTALL_DIR${NC}"
fi

cd "$INSTALL_DIR"
echo ""

# ── Run convert.sh first (required for Cursor, Windsurf, Aider, Qwen) ──
if [ -f "$INSTALL_DIR/scripts/convert.sh" ]; then
  echo -e "${CYAN}Generating tool-specific integration files...${NC}"
  echo -e "${YELLOW}  (this is required for Cursor, Windsurf, Aider and Qwen Code)${NC}"
  echo ""
  bash "$INSTALL_DIR/scripts/convert.sh" --parallel 2>/dev/null
  echo ""
  echo -e "${GREEN}✓ Integration files generated${NC}"
else
  echo -e "${YELLOW}⚠ convert.sh not found, skipping conversion step${NC}"
fi

echo ""

# ── Run interactive installer ────────────────────────────────────────
if [ -f "$INSTALL_DIR/scripts/install.sh" ]; then
  echo -e "${CYAN}Launching interactive installer...${NC}"
  echo ""
  bash "$INSTALL_DIR/scripts/install.sh"
else
  # ── Fallback — install raw .md files for Claude Code ────────────────
  echo -e "${YELLOW}Running fallback install for Claude Code...${NC}"
  mkdir -p "$HOME/.claude/agents"
  for div in engineering design marketing sales product testing support specialized project-management spatial-computing game-development academic; do
    cp -r "$INSTALL_DIR/$div/"*.md "$HOME/.claude/agents/" 2>/dev/null || true
  done
  echo -e "${GREEN}✓ Agents installed to ~/.claude/agents/${NC}"
fi

# ── Success banner ───────────────────────────────────────────────────
echo ""
echo -e "${PURPLE}${BOLD}════════════════════════════════════════${NC}"
echo -e "${GREEN}${BOLD}✓ Agency Agents installed successfully!${NC}"
echo ""
echo -e "  ${CYAN}Browse all 144 agents:${NC}  agencyagents.dev"
echo -e "  ${CYAN}GitHub fork:${NC}            github.com/salmandev/agency-agents"
echo ""
echo -e "  ${YELLOW}Activate any agent in Claude Code:${NC}"
echo -e "  ${BOLD}\"Use the Backend Architect agent to design this API\"${NC}"
echo ""
echo -e "  ${YELLOW}Activate in Cursor:${NC}"
echo -e "  ${BOLD}\"Use the @security-engineer rules to review this code\"${NC}"
echo ""
echo -e "${PURPLE}${BOLD}════════════════════════════════════════${NC}"
echo ""