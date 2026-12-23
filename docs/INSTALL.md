# Installation Guide

`codex-switch` supports **Linux**, **macOS**, and **Windows** with Python 3.10+ and zero third-party `pip` packages.

## Prerequisites

- **Python 3.10+**
- **OpenAI Codex CLI (`codex`)** installed on `PATH`
- **Optional (recommended):** [`fzf`](https://github.com/junegunn/fzf) for the interactive picker window (a built-in numbered selector works automatically if `fzf` is absent)

---

## 1. One-Command Remote Install (No Clone Required)

### Linux / macOS
```bash
curl -fsSL https://raw.githubusercontent.com/ershubhamkrsahu/codex-switch/main/install.sh | bash
```

### Windows (PowerShell)
```powershell
irm https://raw.githubusercontent.com/ershubhamkrsahu/codex-switch/main/install.ps1 | iex
```

### Universal (`uv` / `pipx`)
```bash
uv tool install git+https://github.com/ershubhamkrsahu/codex-switch.git
# or
pipx install git+https://github.com/ershubhamkrsahu/codex-switch.git
```

---

## 2. One-Click / Local Install (From Cloned Repo)

```bash
git clone https://github.com/ershubhamkrsahu/codex-switch.git
cd codex-switch
```

- **Linux:** `./install.sh`
- **macOS:** double-click **`install.command`** in Finder (or run `./install.sh`)
- **Windows:** double-click **`install.cmd`** in File Explorer (or run `.\install.ps1`)

---

## 3. What the Installer Sets Up

| Platform | Binaries Installed | Codex Integration |
| --- | --- | --- |
| **Linux / macOS** | `~/.local/bin/{cs,codex-switch,codex}` | `~/.codex/skills/switch/SKILL.md`, `~/.codex/prompts/switch.md` |
| **Windows** | `%LOCALAPPDATA%\codex-switch\bin\{cs,codex-switch,codex}.cmd` | `%USERPROFILE%\.codex\skills\switch\SKILL.md`, `%USERPROFILE%\.codex\prompts\switch.md` |

The installer automatically adds the bin directory to your shell RC (`~/.zshrc`, `~/.bashrc`, etc.) on Linux/macOS or User `PATH` on Windows. Open a new terminal once after installing.

### Installing `fzf` (Optional)

- **macOS:** `brew install fzf`
- **Ubuntu/Debian:** `sudo apt install fzf`
- **Arch Linux:** `sudo pacman -S fzf`
- **Windows:** `winget install junegunn.fzf`
