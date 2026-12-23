<div align="center">

# ⚡ codex-switch (`cs`)

**Instant multi-account switcher & live quota monitor for OpenAI Codex CLI**

[![Version](https://img.shields.io/badge/version-v1.2.0-38bdf8?style=for-the-badge)](https://github.com/ershubhamkrsahu/codex-switch/releases/tag/v1.2.0)
[![Platforms](https://img.shields.io/badge/platforms-Linux%20%7C%20macOS%20%7C%20Windows-818cf8?style=for-the-badge)](#install)
[![Python](https://img.shields.io/badge/python-3.10%2B-22d3ee?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Codex CLI](https://img.shields.io/badge/OpenAI-Codex%20CLI-10a37f?style=for-the-badge)](https://github.com/openai/codex)
[![Zero Dependencies](https://img.shields.io/badge/deps-zero%20pip%20pkgs-a855f7?style=for-the-badge)](#install)
[![License: MIT](https://img.shields.io/badge/license-MIT-4ade80?style=for-the-badge)](LICENSE)

Switch Google / ChatGPT Codex accounts in **one keystroke** — with live **5h & 7d quota `% left`**, zero token revocation, and **automatic same-chat resume** right from inside Codex (`!cs`).

</div>

---

## Why `codex-switch`?

Logging out and back into OpenAI Codex CLI repeatedly wastes time and **revokes prior `refresh_token`s** when `codex logout` runs. Plus, Codex's background `app-server` daemon caches your old login in memory even if `auth.json` changes on disk.

`codex-switch` solves every piece automatically:

- **Interactive `fzf` Switcher (`cs`)** — Sleek dark-themed picker showing active account, plan, and live **5h / 7d quota `% left`** with progress bars and reset countdowns.
- **Zero-Revocation Browser Login** — `+ Add new account` runs `codex login` inside an isolated temporary `CODEX_HOME`, never calling `codex logout`, so existing accounts stay valid.
- **Token Rotation Sync** — Automatically syncs refreshed `access_token` / `refresh_token` pairs back to `~/.codex/accounts/<name>.json` on every switch and `codex` launch.
- **Live Quota & Health Check (`cs check`)** — Concurrently checks all saved accounts (`VALID` / `REVOKED` / `EXPIRED`), 5h & 7d `% left`, and `access_token` TTL in under a second.
- **Auto-Daemon Reload (`codex` wrapper)** — Seamlessly wraps `codex` in `~/.local/bin/codex`, restarts the `codex app-server` daemon whenever `auth.json` changes, and auto-saves any manual browser login.
- **In-Codex Hot Switching (`!cs`)** — Run `!cs`, `!cs <name>`, or `!cs next` right inside Codex TUI (`!` shell mode) to switch accounts and **automatically restart Codex with the same chat resumed**.
- **Concurrent Multi-Account Sessions (`cs exec`)** — Run multiple accounts simultaneously in separate terminals with isolated `CODEX_HOME` profiles.
- **Graceful Errors** — Clean single-line cancellation and recovery prompts (`Ctrl+C`, corrupt JSON, revoked tokens, missing `fzf` fallback).

---

## Preview

<p align="center">
  <img src="assets/cs-picker.png" alt="codex-switch interactive fzf picker with live quota bars" width="100%" />
</p>

<p align="center">
  <img src="assets/cs-check.png" alt="codex-switch live quota check and status" width="100%" />
</p>

---

## Install

Works on **Linux**, **macOS**, and **Windows**. Requires **Python 3.10+** and **`codex` CLI** (`fzf` optional, strongly recommended for the interactive window). Zero third-party `pip` packages.

### One-Command Remote Install (No Clone Needed)

**Linux / macOS:**
```bash
curl -fsSL https://raw.githubusercontent.com/ershubhamkrsahu/codex-switch/main/install.sh | bash
```

**Windows (PowerShell):**
```powershell
irm https://raw.githubusercontent.com/ershubhamkrsahu/codex-switch/main/install.ps1 | iex
```

**Anywhere via `uv` or `pipx`:**
```bash
uv tool install git+https://github.com/ershubhamkrsahu/codex-switch.git
```

### One-Click / Local Install (From Cloned Repo)

- **Linux:** `./install.sh`
- **macOS:** double-click **`install.command`** in Finder (or run `./install.sh`)
- **Windows:** double-click **`install.cmd`** in File Explorer (or run `.\install.ps1`)

The installer automatically:
1. Installs `cs`, `codex-switch`, and the `codex` wrapper (`~/.local/bin/` on Linux/macOS, `%LOCALAPPDATA%\codex-switch\bin\` on Windows) and adds it to `PATH`.
2. Installs `/prompts:switch` and the `$switch` skill into `~/.codex/` (`%USERPROFILE%\.codex\`).

Open a new terminal once after installing.

---

## Quick Start

```bash
# 1. Open the interactive switcher (add accounts via browser or switch anytime)
cs

# 2. Launch Codex — automatically uses the active cs account
codex

# 3. Switch & launch (or resume) in one command
cs -r        # pick account and open Codex
cs --resume  # pick account and resume last session
```

### Switching Inside an Open Codex Session

Inside Codex TUI (`!` shell mode):

```text
!cs         # opens floating picker window -> auto-restarts Codex & resumes same chat
!cs <name>  # switches directly -> auto-restarts Codex & resumes same chat
!cs next    # toggles to next account -> auto-restarts Codex & resumes same chat
```

---

## Commands & Shortcuts

### CLI Reference

| Command | Alias | Description |
| --- | --- | --- |
| `cs` / `pick` | `p` | Interactive `fzf` account picker with live quota & preview (non-TTY lists/launches popup) |
| `cs <name>` / `use` | `switch`, `u` | Switch directly to `<name>`, verify token health, and reload daemon |
| `cs next` | `cycle` | Cycle to the next saved account |
| `cs save <name>` | `s` | Save current `~/.codex/auth.json` as `<name>` |
| `cs add [name]` | `a` | Add new account via isolated browser `codex login` (auto-named if omitted) |
| `cs reauth <name>` | `refresh` | Re-authenticate a revoked/expired account in browser |
| `cs check` | `doctor` | Check live token health & 5h/7d quota `% left` for all saved accounts |
| `cs status` | `current`, `whoami` | Show active account details, quota bars, and token TTL |
| `cs list` | `ls` | List saved accounts |
| `cs remove <name>` | `rm` | Delete saved account `<name>` |
| `cs exec <name> [-- args]` | `x` | Run `codex` in an isolated `CODEX_HOME` profile (concurrent terminals) |
| `cs --version` | `-V` | Show `codex-switch` version |

### Interactive Picker Keys (`cs`)

| Key | Action |
| --- | --- |
| `Enter` | Switch to selected account (or run selected action) |
| `Ctrl-A` | Add new account via browser OAuth login |
| `Ctrl-R` | Re-authenticate highlighted account |
| `Ctrl-D` | Remove highlighted saved account (with confirmation) |
| `Esc` | Quit cleanly |

---

## Security & Reliability

- **Strict file permissions**: Account files live in `~/.codex/accounts/` (`0700`) and are written atomically via `mkstemp` + `fsync` + `os.replace` with `0600` permissions.
- **Locking**: Swaps on `~/.codex/auth.json` acquire `fcntl.flock` on `~/.codex/auth.json.lock`.
- **No leaked secrets**: Raw `access_token` / `refresh_token` / `id_token` strings are never printed to stdout or stderr; only non-sensitive JWT display metadata and masked usage stats are shown.
- **Path-traversal protection**: Profile labels are validated against `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$`.
- **Daemon & shim safety**: Automatically bypasses conflicting `PATH` shims (e.g., Omarchy's `agent-accounts`), pins `CODEX_HOME`, and restarts the `codex app-server` daemon when `auth.json` changes.

---

## Tests

```bash
python3 -m unittest -v test_codex_switch.py
```

---

## License

[MIT](LICENSE)
