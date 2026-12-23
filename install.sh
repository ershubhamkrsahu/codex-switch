#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="${HOME}/.local/bin"

chmod +x "${REPO_DIR}/codex_switch.py"
mkdir -p "${BIN_DIR}"

ln -sf "${REPO_DIR}/codex_switch.py" "${BIN_DIR}/codex-switch"
ln -sf "${REPO_DIR}/codex_switch.py" "${BIN_DIR}/cs"
ln -sf "${REPO_DIR}/codex_switch.py" "${BIN_DIR}/codex"

mkdir -p "${HOME}/.codex/skills/switch" "${HOME}/.codex/prompts"
ln -sf "${REPO_DIR}/codex-integration/SKILL.md" "${HOME}/.codex/skills/switch/SKILL.md"
ln -sf "${REPO_DIR}/codex-integration/switch.md" "${HOME}/.codex/prompts/switch.md"

echo "Installed:"
echo "  ${BIN_DIR}/codex-switch -> ${REPO_DIR}/codex_switch.py"
echo "  ${BIN_DIR}/cs           -> ${REPO_DIR}/codex_switch.py"
echo "  ${BIN_DIR}/codex        -> ${REPO_DIR}/codex_switch.py (pins active cs account)"
echo "  ~/.codex/skills/switch/SKILL.md"
echo "  ~/.codex/prompts/switch.md (/prompts:switch)"

case ":${PATH}:" in
  *":${BIN_DIR}:"*)
    echo "PATH check: ${BIN_DIR} is in PATH."
    ;;
  *)
    echo "Note: Add ${BIN_DIR} to your PATH in ~/.bashrc or ~/.zshrc:"
    echo "  export PATH=\"\${HOME}/.local/bin:\${PATH}\""
    ;;
esac
