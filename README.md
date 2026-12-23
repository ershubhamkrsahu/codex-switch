# codex-switch

Instant multi-account switcher for OpenAI Codex CLI (`codex-cli`).

Save your logged-in Google/ChatGPT OAuth sessions once (`~/.codex/accounts/*.json`, `0600`) and switch between them instantly via an interactive `fzf` window or CLI — no repeated browser login/logout.

## Install

```bash
./install.sh
```

This symlinks `codex-switch` (and short alias `cs`) into `~/.local/bin/`.

## Quick Start

1. Save your currently logged-in Codex account:
   ```bash
   codex-switch save work
   ```

2. Add another Google/ChatGPT account (runs `codex logout && codex login` once, then saves it):
   ```bash
   codex-switch add personal
   ```

3. Open the interactive switcher window:
   ```bash
   codex-switch
   # or short alias:
   cs
   ```
   Pick an account and press `Enter` to switch `~/.codex/auth.json` atomically.

4. Switch and immediately launch Codex:
   ```bash
   codex-switch pick --run
   # or resume last session after switching:
   codex-switch pick --resume
   ```

## Commands

| Command | Alias | Description |
| --- | --- | --- |
| `codex-switch` / `pick` | `p` | Interactive `fzf` account picker (with numbered fallback) |
| `codex-switch save <name>` | `s` | Save current `~/.codex/auth.json` as `<name>` |
| `codex-switch add <name>` | `a` | Log in to a new account and save as `<name>` |
| `codex-switch use <name>` | `switch`, `u` | Switch directly to `<name>` without picker |
| `codex-switch list` | `ls` | List saved accounts and show active one |
| `codex-switch current` | `whoami` | Show metadata for active account |
| `codex-switch remove <name>` | `rm` | Delete saved account `<name>` |
| `codex-switch exec <name> [-- args]` | `x` | Run `codex` in an isolated `CODEX_HOME` profile (concurrent sessions) |

## Security

- Saved auth files are written atomically with `0600` permissions inside `~/.codex/accounts/` (`0700`).
- `auth.json` swaps acquire `fcntl.flock` on `~/.codex/auth.json.lock`.
- Tokens are never printed to stdout/stderr; only JWT display metadata (`email`, `plan`, `account_id`) is shown.
