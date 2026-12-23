# Usage & Shortcuts

## Daily Workflow

```bash
cs           # open interactive switcher (pick, add, check, reauth, remove)
codex        # launch Codex with the currently active cs account
cs -r        # pick account and immediately launch codex
cs --resume  # pick account and launch `codex resume --last`
```

---

## Switching Inside an Open Codex Session (`!cs`)

In Codex TUI's `!` shell mode:

| Command | Behavior |
| --- | --- |
| `!cs` | Opens a floating terminal window (`foot`/`kitty`/`Terminal.app`/`Windows Terminal`) with the `fzf` picker, then auto-restarts Codex and resumes the same chat |
| `!cs <name>` | Switches directly to `<name>`, restarts Codex, and resumes the same chat |
| `!cs next` | Cycles to the next saved account, restarts Codex, and resumes the same chat |

Codex also installs `/prompts:switch` and the `$switch` skill for agent-assisted switching.

---

## Interactive Picker Shortcuts (`cs`)

| Key | Action |
| --- | --- |
| `Enter` | Switch to selected account (or run selected action) |
| `Ctrl-A` | Add new account via isolated browser OAuth login |
| `Ctrl-R` | Re-authenticate highlighted account in browser |
| `Ctrl-D` | Remove highlighted saved account (with confirmation) |
| `Esc` | Cancel cleanly |

---

## CLI Reference

| Command | Alias | Description |
| --- | --- | --- |
| `cs` / `pick` | `p` | Interactive `fzf` picker with live 5h/7d quota & preview card |
| `cs <name>` / `use` | `switch`, `u` | Switch directly to `<name>`, verify token health, reload daemon |
| `cs next` | `cycle` | Cycle to the next saved account |
| `cs save <name>` | `s` | Save current `auth.json` as `<name>` |
| `cs add [name]` | `a` | Browser login in isolated `CODEX_HOME` (auto-named from email if omitted) |
| `cs reauth <name>` | `refresh` | Re-authenticate a revoked or expired account in browser |
| `cs check` | `doctor` | Concurrently check token health, 5h/7d quota `% left`, and TTL for all accounts |
| `cs status` | `current`, `whoami` | Show active profile details, quota progress bars, and token TTL |
| `cs list` | `ls` | List saved accounts |
| `cs remove <name>` | `rm` | Delete saved account `<name>` |
| `cs exec <name> [-- args]` | `x` | Run `codex` in an isolated `CODEX_HOME` profile (concurrent sessions) |
| `cs --version` | `-V` | Print installed version |
