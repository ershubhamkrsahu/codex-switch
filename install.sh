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
    LINE='export PATH="$HOME/.local/bin:$PATH"'
    for rc in "${HOME}/.bashrc" "${HOME}/.zshrc"; do
      if [[ -f "${rc}" ]] && ! grep -qF '.local/bin' "${rc}"; then
        printf '\n# Added by codex-switch\n%s\n' "${LINE}" >> "${rc}"
        echo "Added ${BIN_DIR} to ${rc}"
      fi
    done
    ;;
esac

echo ""
echo "Done! Open a new terminal (or run 'hash -r' in this one), then run:"
echo "  cs      # pick or add an account"
echo "  codex   # launch Codex with the active cs account"
