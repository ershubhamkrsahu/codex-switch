# codex-switch

Instant multi-account switcher for OpenAI Codex CLI (`codex-cli`).

Save your logged-in Google/ChatGPT OAuth sessions once (`~/.codex/accounts/*.json`, `0600`) and switch between them instantly via an interactive `fzf` window or CLI — no repeated browser login/logout.

## Install (Shareable 1-Step Setup)

Requires: `python3` and `codex` CLI (`fzf` optional, recommended for the picker window).

```bash
git clone https://github.com/ershubhamkrsahu/codex-switch.git
cd codex-switch
./install.sh
```

`install.sh` automatically:
- Installs `cs`, `codex-switch`, and a `codex` wrapper in `~/.local/bin/` (adds `~/.local/bin` to `~/.bashrc` / `~/.zshrc` if missing)
- Installs Codex `/prompts:switch` and `$switch` skill into `~/.codex/`

Open a new terminal once after installing.

## Quick Start

1. Run `cs` to open the picker window and pick **+ Add new account (browser login)** (or **+ Save current login**).
2. Run `codex` anywhere — it automatically uses whichever account is active in `cs` (and auto-prompts browser sign-in if a token is ever revoked/expired).
3. To switch accounts anytime:
   ```bash
   cs          # pick account (verifies keys immediately)
   cs <name>   # switch directly by name
   cs next     # toggle/cycle to next saved account
   cs -r       # pick account and launch codex
   cs --resume # pick account and resume last session
   ```
4. Inside an open Codex TUI (`!` shell mode):
   ```text
   !cs         # opens interactive picker popup window and auto-restarts/resumes chat on switch
   !cs <name>  # switches directly and auto-restarts/resumes the same chat
   !cs next    # cycles to the other account and auto-restarts/resumes the same chat
   ```

## Commands

| Command | Alias | Description |
| --- | --- | --- |
| `codex-switch` / `pick` | `p` | Interactive `fzf` account picker (non-TTY lists accounts) |
| `codex-switch save <name>` | `s` | Save current `~/.codex/auth.json` as `<name>` |
| `codex-switch add <name>` | `a` | Log in to a new account and save as `<name>` |
| `codex-switch reauth <name>` | `refresh` | Re-authenticate a revoked/expired saved account in browser |
| `codex-switch check` | `doctor` | Check live token health & 5h/7d quota `% left` for all saved accounts |
| `codex-switch <name>` / `use` | `switch`, `u` | Switch directly to `<name>` without picker |
| `codex-switch next` | `cycle` | Cycle to the next saved account |
| `codex-switch list` | `ls` | List saved accounts and show active one |
| `codex-switch current` | `whoami`, `status` | Show metadata & token TTL for active account |
| `codex-switch remove <name>` | `rm` | Delete saved account `<name>` |
| `codex-switch exec <name> [-- args]` | `x` | Run `codex` in an isolated `CODEX_HOME` profile (concurrent sessions) |

**Picker shortcuts (`cs`):** `Enter` switch · `Ctrl-A` add via browser · `Ctrl-R` re-auth selected · `Ctrl-D` remove selected · `Esc` quit.

## Security

- Saved auth files are written atomically with `0600` permissions inside `~/.codex/accounts/` (`0700`).
- `auth.json` swaps acquire `fcntl.flock` on `~/.codex/auth.json.lock`.
- Tokens are never printed to stdout/stderr; only JWT display metadata (`email`, `plan`, `account_id`) is shown.
