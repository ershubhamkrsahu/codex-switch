# Architecture & Security

## How `codex-switch` Keeps Accounts Working

1. **Zero-Revocation Login (`add` / `reauth`)**
   - Running `codex logout` revokes OAuth `refresh_token`s server-side.
   - `codex-switch add` never calls `codex logout`; it launches `codex login` inside an isolated temporary `CODEX_HOME`, captures the new `auth.json`, saves it under `~/.codex/accounts/<name>.json`, and activates it.
2. **Token Rotation Sync**
   - Whenever Codex silently refreshes an `access_token` / `refresh_token` pair, `cs` and the `codex` wrapper sync the updated active `auth.json` back into the matching `~/.codex/accounts/<name>.json` before switching away.
   - Any manual browser login done inside Codex directly is automatically saved so it is never lost on future switches.
3. **Daemon Reload (`app-server`)**
   - Codex CLI TUI connects to a persistent background `codex app-server` daemon that caches auth in memory.
   - `switch_account`, `add`, and `reauth` restart the daemon automatically (and the `codex` wrapper detects if `auth.json` is newer than `daemon.pid`) so Codex TUI always reflects the selected account.
4. **Same-Chat Auto-Resume (`!cs`)**
   - The `codex` wrapper records a `.wrapper-<pid>.json` marker while Codex TUI is running.
   - `!cs` / `!cs next` locates the active wrapper (walking parent PIDs or matching `cwd` when executed via Codex's daemon), writes `.restart-<pid>.json` with `CODEX_THREAD_ID`, and terminates the TUI process cleanly.
   - The wrapper restores terminal state (`termios` + alt-screen exit), restarts the daemon with the new `auth.json`, and relaunches `codex resume <thread-id>`.

---

## Security Practices

- **Strict Permissions (POSIX)**: `~/.codex/accounts/` is created with `0700` and saved auth JSON files are written atomically (`mkstemp` + `fsync` + `os.replace`) with `0600`.
- **File Locking**: Updates to `auth.json` acquire `fcntl.flock` (POSIX) or `msvcrt.locking` (Windows) on `auth.json.lock`.
- **Zero Token Leakage**: Raw `access_token`, `refresh_token`, and `id_token` strings are never printed; only JWT display metadata (`email`, `plan`, `account_id`, `exp`) and quota percentages from `/backend-api/codex/usage` are shown.
- **Path-Traversal Guard**: Profile names must match `^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$`.
- **Shim Safety**: Skips conflicting wrappers on `PATH` (such as Omarchy's `agent-accounts` shim) and pins `CODEX_HOME`.

---

## Cross-Platform Notes

- **Linux**: Uses `/proc/<pid>/stat`, `fcntl.flock`, `termios`, and `xdg-terminal-exec` / `foot` / `kitty` / `alacritty` / `ghostty` / `wezterm` for `!cs` popups.
- **macOS**: Uses `ps -o ppid=` for parent PID lookup and `osascript` (`Terminal.app`) for `!cs` popups.
- **Windows**: Uses `msvcrt.locking`, Win32 `SetConsoleMode` VT100 ANSI support, `CreateToolhelp32Snapshot` / `OpenProcess` PID inspection, `shutil` copy fallback when `os.symlink` lacks privileges, `wt` / `cmd start` popups, and `codex.cmd` with `CODEX_SWITCH_AS_CODEX=1`.

---

## Tests

```bash
python3 -m unittest -v test_codex_switch.py
```
