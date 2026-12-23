# codex-switch

Instant multi-account switcher for OpenAI Codex CLI (`codex-cli`).

Save your logged-in Google/ChatGPT OAuth sessions once (`~/.codex/accounts/*.json`, `0600`) and switch between them instantly via an interactive `fzf` window or CLI — no repeated browser login/logout.

## Install

```bash
./install.sh
```

This symlinks `codex-switch` (and short alias `cs`) into `~/.local/bin/`.

## Quick Start (Super Easy)

Just run:

```bash
cs
```

The interactive `fzf` window lets you:
- **Pick any saved account** (`Enter` to switch instantly)
- **`+ Save current login (<email>)`** (auto-suggests a profile name)
- **`+ Add new account (browser login)`** (auto-saves current login if unsaved, opens browser OAuth via `codex login`, and saves + activates the new account)

Or launch Codex right after picking/adding:
```bash
cs -r        # switch/add and launch codex
cs --resume  # switch/add and run `codex resume --last`
```

## Commands

| Command | Alias | Description |
| --- | --- | --- |
| `codex-switch` / `pick` | `p` | Interactive `fzf` account picker (with numbered fallback) |
| `codex-switch save <name>` | `s` | Save current `~/.codex/auth.json` as `<name>` |
| `codex-switch add <name>` | `a` | Log in to a new account and save as `<name>` |
| `codex-switch reauth <name>` | `refresh` | Re-authenticate a revoked/expired saved account in browser |
| `codex-switch check` | `doctor` | Check live token health (`VALID` / `REVOKED`) for all saved accounts |
| `codex-switch use <name>` | `switch`, `u` | Switch directly to `<name>` without picker |
| `codex-switch list` | `ls` | List saved accounts and show active one |
| `codex-switch current` | `whoami` | Show metadata for active account |
| `codex-switch remove <name>` | `rm` | Delete saved account `<name>` |
| `codex-switch exec <name> [-- args]` | `x` | Run `codex` in an isolated `CODEX_HOME` profile (concurrent sessions) |

## Security

- Saved auth files are written atomically with `0600` permissions inside `~/.codex/accounts/` (`0700`).
- `auth.json` swaps acquire `fcntl.flock` on `~/.codex/auth.json.lock`.
- Tokens are never printed to stdout/stderr; only JWT display metadata (`email`, `plan`, `account_id`) is shown.
