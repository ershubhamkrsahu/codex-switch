#!/usr/bin/env bash
set -euo pipefail

REPO_URL="https://github.com/ershubhamkrsahu/codex-switch.git"
RAW_BASE="https://raw.githubusercontent.com/ershubhamkrsahu/codex-switch/main"
DEFAULT_INSTALL_DIR="${HOME}/.local/share/codex-switch"
BIN_DIR="${HOME}/.local/bin"

SCRIPT_DIR=""
if [[ -n "${BASH_SOURCE[0]:-}" ]] && [[ -f "${BASH_SOURCE[0]}" ]]; then
  SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
fi

if [[ -n "${SCRIPT_DIR}" ]] && [[ -f "${SCRIPT_DIR}/codex_switch.py" ]]; then
  REPO_DIR="${SCRIPT_DIR}"
else
  REPO_DIR="${DEFAULT_INSTALL_DIR}"
  if command -v git >/dev/null 2>&1; then
    if [[ -d "${REPO_DIR}/.git" ]]; then
      echo "Updating ${REPO_DIR}..."
      git -C "${REPO_DIR}" pull --ff-only origin main >/dev/null 2>&1 || true
    else
      echo "Cloning codex-switch into ${REPO_DIR}..."
      mkdir -p "$(dirname "${REPO_DIR}")"
      git clone --depth 1 "${REPO_URL}" "${REPO_DIR}"
    fi
  else
    echo "Downloading codex-switch into ${REPO_DIR}..."
    mkdir -p "${REPO_DIR}/codex-integration"
    curl -fsSL "${RAW_BASE}/codex_switch.py" -o "${REPO_DIR}/codex_switch.py"
    curl -fsSL "${RAW_BASE}/codex-integration/SKILL.md" -o "${REPO_DIR}/codex-integration/SKILL.md"
    curl -fsSL "${RAW_BASE}/codex-integration/switch.md" -o "${REPO_DIR}/codex-integration/switch.md"
  fi
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: python3 (3.10+) is required." >&2
  exit 1
fi

chmod +x "${REPO_DIR}/codex_switch.py"
mkdir -p "${BIN_DIR}"

ln -sf "${REPO_DIR}/codex_switch.py" "${BIN_DIR}/codex-switch"
ln -sf "${REPO_DIR}/codex_switch.py" "${BIN_DIR}/cs"
ln -sf "${REPO_DIR}/codex_switch.py" "${BIN_DIR}/codex"

mkdir -p "${HOME}/.codex/skills/switch" "${HOME}/.codex/prompts"
if [[ -f "${REPO_DIR}/codex-integration/SKILL.md" ]]; then
  ln -sf "${REPO_DIR}/codex-integration/SKILL.md" "${HOME}/.codex/skills/switch/SKILL.md"
fi
if [[ -f "${REPO_DIR}/codex-integration/switch.md" ]]; then
  ln -sf "${REPO_DIR}/codex-integration/switch.md" "${HOME}/.codex/prompts/switch.md"
fi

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
    UPDATED=0
    for rc in "${HOME}/.zshrc" "${HOME}/.bashrc" "${HOME}/.zprofile" "${HOME}/.bash_profile"; do
      if [[ -f "${rc}" ]] && ! grep -qF '.local/bin' "${rc}"; then
        printf '\n# Added by codex-switch\n%s\n' "${LINE}" >> "${rc}"
        echo "Added ${BIN_DIR} to ${rc}"
        UPDATED=1
      fi
    done
    if [[ "${UPDATED}" -eq 0 ]]; then
      TARGET_RC="${HOME}/.zshrc"
      [[ "$(basename "${SHELL:-bash}")" == "bash" ]] && TARGET_RC="${HOME}/.bashrc"
      printf '\n# Added by codex-switch\n%s\n' "${LINE}" >> "${TARGET_RC}"
      echo "Created/updated ${TARGET_RC} with ${BIN_DIR} in PATH."
    fi
    ;;
esac

if ! command -v fzf >/dev/null 2>&1; then
  echo ""
  echo "Tip: Install 'fzf' for the interactive window (optional; numbered selector works without it):"
  if [[ "$(uname -s)" == "Darwin" ]]; then
    echo "  brew install fzf"
  else
    echo "  sudo apt install fzf   # or: sudo pacman -S fzf"
  fi
fi

echo ""
echo "Done! Open a new terminal (or run 'hash -r' in this one), then run:"
echo "  cs      # pick or add an account"
echo "  codex   # launch Codex with the active cs account"
