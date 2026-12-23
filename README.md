<div align="center">

# ⚡ codex-switch (`cs`)

**Instant multi-account switcher & live quota monitor for OpenAI Codex CLI**

[![Version](https://img.shields.io/badge/version-v1.2.0-38bdf8?style=for-the-badge)](https://github.com/ershubhamkrsahu/codex-switch/releases/tag/v1.2.0)
[![Platforms](https://img.shields.io/badge/platforms-Linux%20%7C%20macOS%20%7C%20Windows-818cf8?style=for-the-badge)](docs/INSTALL.md)
[![Python](https://img.shields.io/badge/python-3.10%2B-22d3ee?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Codex CLI](https://img.shields.io/badge/OpenAI-Codex%20CLI-10a37f?style=for-the-badge)](https://github.com/openai/codex)
[![Zero Dependencies](https://img.shields.io/badge/deps-zero%20pip%20pkgs-a855f7?style=for-the-badge)](docs/INSTALL.md)
[![License: MIT](https://img.shields.io/badge/license-MIT-4ade80?style=for-the-badge)](LICENSE)

Switch Google / ChatGPT Codex accounts in **one keystroke** — with live **5h & 7d quota `% left`**, zero token revocation, and **automatic same-chat resume** from inside Codex (`!cs`).

</div>

---

## Preview

<p align="center">
  <img src="assets/cs-picker.png" alt="codex-switch interactive fzf picker with live quota bars" width="100%" />
</p>

<p align="center">
  <img src="assets/cs-check.png" alt="codex-switch live quota check and status" width="100%" />
</p>

---

## Highlights

- **Interactive `fzf` Window (`cs`)** — Dark-themed picker with active indicators, plans, and live **5h / 7d quota `% left`** bars.
- **Zero-Revocation Browser Auth** — Runs `codex login` in an isolated temp `CODEX_HOME` (never calls `codex logout`).
- **Auto-Sync & Daemon Reload** — Syncs rotated refresh tokens back to `~/.codex/accounts/` and restarts Codex's `app-server` daemon so `codex` always opens signed in.
- **In-Codex Hot Switch (`!cs`)** — Run `!cs`, `!cs <name>`, or `!cs next` inside Codex TUI to switch and automatically resume the same chat.
- **Cross-Platform** — Works on **Linux**, **macOS**, and **Windows** with zero third-party `pip` dependencies.

---

## One-Command Install

**Linux / macOS:**
```bash
curl -fsSL https://raw.githubusercontent.com/ershubhamkrsahu/codex-switch/main/install.sh | bash
```

**Windows (PowerShell):**
```powershell
irm https://raw.githubusercontent.com/ershubhamkrsahu/codex-switch/main/install.ps1 | iex
```

**Anywhere via `uv`:**
```bash
uv tool install git+https://github.com/ershubhamkrsahu/codex-switch.git
```

Or double-click **`install.command`** (macOS) / **`install.cmd`** (Windows) from a cloned repo.

---

## Quick Start

```bash
cs           # open interactive switcher (or add accounts via browser)
codex        # launch Codex — automatically uses the active cs account
cs check     # check live token health + 5h/7d quota % left across all accounts
```

---

## Documentation

| Guide | Covers |
| --- | --- |
| [**Installation**](docs/INSTALL.md) | 1-line remote install, 1-click Finder/Explorer installers, `uv`/`pipx`, `PATH` & `fzf` setup |
| [**Usage & Shortcuts**](docs/USAGE.md) | CLI commands, `fzf` keybindings (`Ctrl-A`/`Ctrl-R`/`Ctrl-D`), in-Codex `!cs` resume, concurrent `exec` |
| [**Architecture & Security**](docs/ARCHITECTURE.md) | Token rotation sync, daemon reload, atomic `0600` writes, file locking, cross-platform internals |

---

## License

[MIT](LICENSE)
