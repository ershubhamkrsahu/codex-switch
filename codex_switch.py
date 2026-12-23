#!/usr/bin/env python3
"""Instant multi-account switcher for OpenAI Codex CLI."""

from __future__ import annotations

import argparse
import base64
import ctypes
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    import fcntl
except ImportError:
    fcntl = None  # type: ignore[assignment]

try:
    import msvcrt
except ImportError:
    msvcrt = None  # type: ignore[assignment]

try:
    import termios
except ImportError:
    termios = None  # type: ignore[assignment]

VERSION = "1.2.0"
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
RESERVED_NAMES = {".", "..", "current", "active", "default"}
ACTION_ADD = "__ACTION_ADD__"
ACTION_SAVE_CURRENT = "__ACTION_SAVE_CURRENT__"
ACTION_CHECK = "__ACTION_CHECK__"
REAUTH_PREFIX = "__REAUTH__:"
DELETE_PREFIX = "__DELETE__:"

ANSI_RESET = "\033[0m"
ANSI_BOLD = "\033[1m"
ANSI_DIM = "\033[2m"
ANSI_RED = "\033[31m"
ANSI_GREEN = "\033[32m"
ANSI_YELLOW = "\033[33m"
ANSI_CYAN = "\033[36m"
ANSI_BRIGHT_CYAN = "\033[96m"
ANSI_BRIGHT_WHITE = "\033[97m"
_WIN_VT_READY: bool | None = None


def _ensure_windows_vt() -> bool:
    """Enable ANSI VT100 processing on Windows console handles when possible."""
    global _WIN_VT_READY
    if _WIN_VT_READY is not None:
        return _WIN_VT_READY
    if os.name != "nt":
        _WIN_VT_READY = True
        return True
    try:
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_ulong()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)
            _WIN_VT_READY = True
            return True
    except Exception:
        pass
    _WIN_VT_READY = bool(os.environ.get("WT_SESSION") or os.environ.get("TERM_PROGRAM"))
    return _WIN_VT_READY


def color_enabled() -> bool:
    """Return True if ANSI color output should be used on stdout."""
    if os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
        return False
    if not sys.stdout.isatty():
        return False
    return _ensure_windows_vt()


def style(text: str, *codes: str, force: bool = False) -> str:
    """Wrap text in ANSI escape codes when enabled."""
    if not codes or (not force and not color_enabled()):
        return text
    return f"{''.join(codes)}{text}{ANSI_RESET}"


@dataclass(frozen=True)
class AccountInfo:
    """Non-sensitive metadata extracted from a Codex auth.json file."""

    name: str
    path: Path
    auth_mode: str
    email: str
    plan: str
    account_id: str
    login_owner_id: str
    last_refresh: str
    fingerprint: str
    access_exp: int | None = None
    provenance: str = "-"


@dataclass(frozen=True)
class UsageInfo:
    """Live token health and rate-limit quota remaining from Codex backend."""

    status: str
    detail: str
    primary_left: int | None = None
    primary_reset_sec: int | None = None
    secondary_left: int | None = None
    secondary_reset_sec: int | None = None
    allowed: bool | None = None


def get_codex_home() -> Path:
    """Return the active Codex home directory."""
    env_home = os.environ.get("CODEX_HOME")
    if env_home:
        return Path(env_home).expanduser()
    return Path.home() / ".codex"


def get_accounts_dir(codex_home: Path | None = None) -> Path:
    """Return the directory where saved account auth files are stored."""
    home = codex_home or get_codex_home()
    return home / "accounts"


def get_profiles_dir(codex_home: Path | None = None) -> Path:
    """Return the directory for isolated CODEX_HOME profiles."""
    home = codex_home or get_codex_home()
    return home / "profiles"


def validate_name(name: str) -> str:
    """Validate an account profile name to prevent path traversal."""
    if not name or name in RESERVED_NAMES or not NAME_RE.match(name):
        raise ValueError(
            f"Invalid account name '{name}'. Use 1-64 chars: letters, digits, '.', '_', '-'."
        )
    return name


def derive_profile_name(email: str, codex_home: Path | None = None) -> str:
    """Derive a clean, unique profile name from an email address."""
    local = email.split("@", 1)[0] if "@" in email else email
    base = re.sub(r"[^A-Za-z0-9._-]+", "-", local).strip(".-_") or "account"
    base = base[:48]
    if base in RESERVED_NAMES:
        base = f"{base}-1"

    accounts_dir = get_accounts_dir(codex_home)
    candidate = base
    idx = 2
    while (accounts_dir / f"{candidate}.json").exists():
        candidate = f"{base}-{idx}"
        idx += 1
    return validate_name(candidate)


def decode_jwt_payload(token: str) -> dict[str, Any]:
    """Decode the payload of a JWT without verifying signature (display only)."""
    if not token or "." not in token:
        return {}
    parts = token.split(".")
    if len(parts) < 2:
        return {}
    payload_b64 = parts[1]
    padding = "=" * (-len(payload_b64) % 4)
    try:
        raw = base64.urlsafe_b64decode(payload_b64 + padding)
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def compute_fingerprint(auth_data: dict[str, Any]) -> str:
    """Compute a stable fingerprint for matching active auth against saved accounts."""
    tokens = auth_data.get("tokens")
    if isinstance(tokens, dict):
        owner = str(tokens.get("login_owner_id") or "")
        acc = str(tokens.get("account_id") or "")
        if owner or acc:
            return hashlib.sha256(f"{owner}:{acc}".encode("utf-8")).hexdigest()[:16]
    api_key = auth_data.get("OPENAI_API_KEY")
    if api_key:
        return hashlib.sha256(f"apikey:{api_key}".encode("utf-8")).hexdigest()[:16]
    canonical = json.dumps(auth_data, sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def parse_auth_info(name: str, path: Path, auth_data: dict[str, Any]) -> AccountInfo:
    """Extract display metadata from parsed auth.json data."""
    auth_mode = str(auth_data.get("auth_mode") or "unknown")
    last_refresh = str(auth_data.get("last_refresh") or "-")
    tokens = auth_data.get("tokens") if isinstance(auth_data.get("tokens"), dict) else {}

    id_claims = decode_jwt_payload(str(tokens.get("id_token") or ""))
    access_claims = decode_jwt_payload(str(tokens.get("access_token") or ""))
    auth_claims = id_claims.get("https://api.openai.com/auth")
    if not isinstance(auth_claims, dict):
        auth_claims = {}

    email = str(id_claims.get("email") or "-")
    plan = str(auth_claims.get("chatgpt_plan_type") or "-")
    account_id = str(tokens.get("account_id") or auth_claims.get("chatgpt_account_id") or "-")
    login_owner_id = str(tokens.get("login_owner_id") or "-")
    raw_exp = access_claims.get("exp")
    access_exp = int(raw_exp) if isinstance(raw_exp, (int, float)) else None

    prov_obj = tokens.get("oauth_provenance")
    if isinstance(prov_obj, dict):
        issuer = str(prov_obj.get("issuer") or "")
        provenance = "openai-oauth" if "openai.com" in issuer else (issuer or "oauth")
    elif prov_obj:
        provenance = str(prov_obj)
    else:
        provenance = auth_mode

    if auth_mode == "api_key" or (auth_data.get("OPENAI_API_KEY") and not tokens):
        email = "API Key"
        plan = "api"
        provenance = "api_key"

    return AccountInfo(
        name=name,
        path=path,
        auth_mode=auth_mode,
        email=email,
        plan=plan,
        account_id=account_id,
        login_owner_id=login_owner_id,
        last_refresh=last_refresh,
        fingerprint=compute_fingerprint(auth_data),
        access_exp=access_exp,
        provenance=provenance,
    )


def read_json_file(path: Path) -> dict[str, Any]:
    """Read and validate a JSON object file."""
    try:
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return data


def _chmod_if_posix(target: int | Path, mode: int) -> None:
    """Apply POSIX file/dir permissions on non-Windows platforms."""
    if os.name == "nt":
        return
    try:
        os.chmod(target, mode)
    except OSError:
        pass


def atomic_write_secret(dest: Path, data: dict[str, Any], lock_path: Path | None = None) -> None:
    """Atomically write JSON data to dest with 0600 permissions, optionally under file lock."""
    dest.parent.mkdir(parents=True, exist_ok=True)

    def _write() -> None:
        fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.", dir=str(dest.parent))
        tmp_path = Path(tmp_name)
        try:
            _chmod_if_posix(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, dest)
            _chmod_if_posix(dest, 0o600)
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            raise

    if lock_path is not None:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with lock_path.open("a+", encoding="utf-8") as lock_file:
            if fcntl is not None:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
                try:
                    _write()
                finally:
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
            elif msvcrt is not None:
                locked = False
                try:
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)  # type: ignore[attr-defined]
                    locked = True
                except OSError:
                    pass
                try:
                    _write()
                finally:
                    if locked:
                        try:
                            lock_file.seek(0)
                            msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)  # type: ignore[attr-defined]
                        except OSError:
                            pass
            else:
                _write()
    else:
        _write()


def ensure_secure_dir(path: Path) -> None:
    """Create directory if missing and enforce 0700 permissions on POSIX."""
    path.mkdir(parents=True, exist_ok=True)
    _chmod_if_posix(path, 0o700)


def list_saved_accounts(codex_home: Path | None = None) -> list[AccountInfo]:
    """Return sorted metadata for all saved accounts."""
    accounts_dir = get_accounts_dir(codex_home)
    if not accounts_dir.exists():
        return []
    items: list[AccountInfo] = []
    for entry in sorted(accounts_dir.glob("*.json")):
        try:
            data = read_json_file(entry)
            items.append(parse_auth_info(entry.stem, entry, data))
        except Exception:
            continue
    return items


def get_active_info(codex_home: Path | None = None) -> AccountInfo | None:
    """Return metadata for the currently active ~/.codex/auth.json, or None."""
    home = codex_home or get_codex_home()
    auth_path = home / "auth.json"
    if not auth_path.exists():
        return None
    data = read_json_file(auth_path)
    return parse_auth_info("active", auth_path, data)


def find_active_saved_name(
    accounts: list[AccountInfo], active: AccountInfo | None
) -> str | None:
    """Return the saved account name matching the currently active auth.json."""
    if active is None:
        return None
    for acc in accounts:
        if acc.fingerprint == active.fingerprint:
            return acc.name
    return None


def save_account(name: str, force: bool = False, codex_home: Path | None = None) -> AccountInfo:
    """Save current auth.json into accounts/<name>.json."""
    validate_name(name)
    home = codex_home or get_codex_home()
    auth_path = home / "auth.json"
    if not auth_path.exists():
        raise FileNotFoundError(f"No active auth found at {auth_path}. Run `codex login` first.")

    accounts_dir = get_accounts_dir(home)
    ensure_secure_dir(accounts_dir)
    dest = accounts_dir / f"{name}.json"
    if dest.exists() and not force:
        raise FileExistsError(
            f"Account '{name}' already exists. Pass --force to overwrite."
        )

    data = read_json_file(auth_path)
    atomic_write_secret(dest, data)
    return parse_auth_info(name, dest, data)


def restart_codex_daemon_if_running(codex_home: Path | None = None) -> bool:
    """Restart codex app-server daemon if running so it drops stale in-memory auth."""
    home = codex_home or get_codex_home()
    daemon_pid = home / "app-server-daemon" / "daemon.pid"
    control_sock = home / "app-server-control" / "app-server-control.sock"
    if not daemon_pid.exists() and not control_sock.exists():
        return False

    codex_bin = find_codex_binary()
    if not codex_bin:
        return False

    env = os.environ.copy()
    env["CODEX_HOME"] = str(home)
    try:
        res = subprocess.run(
            [codex_bin, "app-server", "daemon", "restart"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
        )
        return res.returncode == 0
    except Exception:
        return False


def daemon_is_stale_for_auth(codex_home: Path | None = None) -> bool:
    """Return True if auth.json is newer than the running app-server daemon pid file."""
    home = codex_home or get_codex_home()
    auth_path = home / "auth.json"
    daemon_pid = home / "app-server-daemon" / "daemon.pid"
    if not auth_path.exists() or not daemon_pid.exists():
        return False
    try:
        return auth_path.stat().st_mtime > daemon_pid.stat().st_mtime
    except OSError:
        return False


def sync_active_to_saved(codex_home: Path | None = None, auto_save_unsaved: bool = False) -> str | None:
    """Persist active auth.json back to its matching saved profile (or auto-save if new)."""
    home = codex_home or get_codex_home()
    auth_path = home / "auth.json"
    if not auth_path.exists():
        return None
    try:
        active = get_active_info(home)
        if active is None:
            return None
        accounts = list_saved_accounts(home)
        matched = find_active_saved_name(accounts, active)
        data = read_json_file(auth_path)
        if matched is None:
            if not auto_save_unsaved:
                return None
            matched = derive_profile_name(active.email, codex_home=home)
            ensure_secure_dir(get_accounts_dir(home))
        atomic_write_secret(get_accounts_dir(home) / f"{matched}.json", data)
        return matched
    except Exception:
        return None


def switch_account(name: str, codex_home: Path | None = None) -> AccountInfo:
    """Switch active auth.json to <name>, syncing current tokens and refreshing daemon."""
    validate_name(name)
    home = codex_home or get_codex_home()
    src = get_accounts_dir(home) / f"{name}.json"
    if not src.exists():
        raise FileNotFoundError(f"Saved account '{name}' not found.")

    sync_active_to_saved(home, auto_save_unsaved=True)
    data = read_json_file(src)
    auth_path = home / "auth.json"
    lock_path = home / "auth.json.lock"
    atomic_write_secret(auth_path, data, lock_path=lock_path)

    # Keep isolated profile in sync if it already exists.
    profile_dir = get_profiles_dir(home) / name
    if profile_dir.exists():
        atomic_write_secret(
            profile_dir / "auth.json", data, lock_path=profile_dir / "auth.json.lock"
        )

    # Avoid restarting daemon synchronously when invoked from inside an active Codex TUI (!cs),
    # because the connected TUI/MCP sessions can stall `daemon restart`. The `codex` wrapper
    # detects the newer auth.json mtime and restarts the daemon cleanly on next launch.
    if not os.environ.get("CODEX_THREAD_ID"):
        restart_codex_daemon_if_running(home)
    return parse_auth_info(name, src, data)


def fetch_account_usage(auth_data: dict[str, Any], timeout: float = 4.0) -> UsageInfo:
    """Fetch live token health and remaining 5h/7d quota percentages."""
    auth_mode = str(auth_data.get("auth_mode") or "")
    if auth_mode == "api_key" or (auth_data.get("OPENAI_API_KEY") and not auth_data.get("tokens")):
        return UsageInfo(status="api_key", detail="API key configured")

    tokens = auth_data.get("tokens") if isinstance(auth_data.get("tokens"), dict) else {}
    access_token = str(tokens.get("access_token") or "")
    account_id = str(tokens.get("account_id") or "")
    if not access_token:
        return UsageInfo(status="revoked", detail="missing access_token")

    headers = {
        "Authorization": f"Bearer {access_token}",
        "User-Agent": "codex-cli/0.179.0",
    }
    if account_id:
        headers["ChatGPT-Account-Id"] = account_id

    req = urllib.request.Request(
        "https://chatgpt.com/backend-api/codex/usage",
        headers=headers,
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if not (200 <= resp.status < 300):
                return UsageInfo(status="unknown", detail=f"HTTP {resp.status}")
            payload = json.loads(resp.read().decode("utf-8", "ignore") or "{}")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "ignore")
        code = exc.code
        exc.close()
        if code == 401:
            if "token_revoked" in body:
                return UsageInfo(status="revoked", detail="token_revoked")
            return UsageInfo(status="expired", detail="HTTP 401 unauthorized")
        return UsageInfo(status="unknown", detail=f"HTTP {code}")
    except Exception as exc:
        return UsageInfo(status="unknown", detail=str(exc))

    rate_limit = payload.get("rate_limit") if isinstance(payload, dict) else None
    if not isinstance(rate_limit, dict):
        return UsageInfo(status="valid", detail="OK")

    def _window(win: Any) -> tuple[int | None, int | None]:
        if not isinstance(win, dict):
            return (None, None)
        used = win.get("used_percent")
        left = max(0, min(100, 100 - int(round(float(used))))) if isinstance(used, (int, float)) else None
        reset_sec = win.get("reset_after_seconds")
        rsec = max(0, int(reset_sec)) if isinstance(reset_sec, (int, float)) else None
        return (left, rsec)

    p_left, p_reset = _window(rate_limit.get("primary_window"))
    s_left, s_reset = _window(rate_limit.get("secondary_window"))
    allowed = rate_limit.get("allowed")
    return UsageInfo(
        status="valid",
        detail="OK",
        primary_left=p_left,
        primary_reset_sec=p_reset,
        secondary_left=s_left,
        secondary_reset_sec=s_reset,
        allowed=bool(allowed) if allowed is not None else None,
    )


def fetch_all_usage(accounts: list[AccountInfo], timeout: float = 3.5) -> dict[str, UsageInfo]:
    """Concurrently fetch usage/health for all saved accounts."""
    if not accounts:
        return {}

    def _one(acc: AccountInfo) -> tuple[str, UsageInfo]:
        try:
            data = read_json_file(acc.path)
            return (acc.name, fetch_account_usage(data, timeout=timeout))
        except Exception as exc:
            return (acc.name, UsageInfo(status="unknown", detail=str(exc)))

    with ThreadPoolExecutor(max_workers=min(6, len(accounts))) as pool:
        return dict(pool.map(_one, accounts))


def check_account_health(auth_data: dict[str, Any], timeout: float = 5.0) -> tuple[str, str]:
    """Check whether an account's access token is accepted by Codex backend.

    Returns (status, detail) where status is one of:
    'valid', 'revoked', 'expired', 'api_key', 'unknown'.
    """
    auth_mode = str(auth_data.get("auth_mode") or "")
    if auth_mode == "api_key" or (auth_data.get("OPENAI_API_KEY") and not auth_data.get("tokens")):
        return ("api_key", "API key configured")

    tokens = auth_data.get("tokens") if isinstance(auth_data.get("tokens"), dict) else {}
    access_token = str(tokens.get("access_token") or "")
    account_id = str(tokens.get("account_id") or "")
    if not access_token:
        return ("revoked", "missing access_token")

    headers = {
        "Authorization": f"Bearer {access_token}",
        "User-Agent": "codex-cli/0.179.0",
    }
    if account_id:
        headers["ChatGPT-Account-Id"] = account_id

    req = urllib.request.Request(
        "https://chatgpt.com/backend-api/codex/models?client_version=0.179.0",
        headers=headers,
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if 200 <= resp.status < 300:
                return ("valid", "OK")
            return ("unknown", f"HTTP {resp.status}")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "ignore")
        code = exc.code
        exc.close()
        if code == 401:
            if "token_revoked" in body:
                return ("revoked", "token_revoked")
            return ("expired", "HTTP 401 unauthorized")
        return ("unknown", f"HTTP {code}")
    except Exception as exc:
        return ("unknown", str(exc))


def remove_account(name: str, codex_home: Path | None = None) -> None:
    """Delete a saved account profile."""
    validate_name(name)
    target = get_accounts_dir(codex_home) / f"{name}.json"
    if not target.exists():
        raise FileNotFoundError(f"Saved account '{name}' not found.")
    target.unlink()


def format_last_refresh(raw: str) -> str:
    """Format ISO timestamp into short UTC/local readable date."""
    if not raw or raw == "-":
        return "-"
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    except Exception:
        return raw[:19]


def format_expiry_remaining(access_exp: int | None) -> str:
    """Format remaining lifetime of an access token."""
    if access_exp is None:
        return "-"
    remaining = int(access_exp - time.time())
    if remaining <= 0:
        return "Expired"
    days, rem = divmod(remaining, 86400)
    hours, rem = divmod(rem, 3600)
    mins = rem // 60
    if days > 0:
        return f"{days}d {hours}h left"
    if hours > 0:
        return f"{hours}h {mins}m left"
    return f"{max(1, mins)}m left"


def format_duration_short(seconds: int | None) -> str:
    """Format seconds into compact human duration like '4h 12m'."""
    if seconds is None:
        return "-"
    if seconds <= 0:
        return "now"
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    mins = rem // 60
    if days > 0:
        return f"{days}d {hours}h"
    if hours > 0:
        return f"{hours}h {mins}m"
    return f"{max(1, mins)}m"


def format_quota_bar(pct: int | None, width: int = 10, ansi: bool = False) -> str:
    """Render a compact progress bar like '[█████████░] 91%'."""
    if pct is None:
        return "-"
    filled = max(0, min(width, round(pct * width / 100)))
    bar = "█" * filled + "░" * (width - filled)
    txt = f"[{bar}] {pct}%"
    if not ansi:
        return txt
    color = ANSI_GREEN if pct >= 50 else (ANSI_YELLOW if pct >= 20 else ANSI_RED)
    return style(txt, color, ANSI_BOLD, force=True)


def format_quota_compact(usage: UsageInfo | None, ansi: bool = False) -> str:
    """Format compact 5h/7d percentage left for list/picker rows."""
    if usage is None:
        return ""
    if usage.status in ("revoked", "expired"):
        txt = f"[{usage.status.upper()}]"
        return style(txt, ANSI_RED, ANSI_BOLD, force=True) if ansi else txt
    parts: list[str] = []
    for label, pct in (("5h", usage.primary_left), ("7d", usage.secondary_left)):
        if pct is None:
            continue
        seg = f"{label}:{pct:>3}%"
        if ansi:
            color = ANSI_GREEN if pct >= 50 else (ANSI_YELLOW if pct >= 20 else ANSI_RED)
            seg = style(seg, color, force=True)
        parts.append(seg)
    return " ".join(parts)


def format_row(
    acc: AccountInfo,
    is_active: bool,
    ansi: bool = False,
    usage: UsageInfo | None = None,
) -> str:
    """Format a single account row for display/picker."""
    quota = format_quota_compact(usage, ansi=ansi)
    quota_col = f"  {quota}" if quota else ""
    if not ansi:
        marker = "*" if is_active else " "
        badge = " [ACTIVE]" if is_active else ""
        return f"{marker} {acc.name:<18} {acc.email:<30} {acc.plan:<7}{quota_col}{badge}"

    dot = style("●", ANSI_GREEN, ANSI_BOLD, force=True) if is_active else style("○", ANSI_DIM, force=True)
    name_txt = f"{acc.name:<18}"
    name_styled = style(name_txt, ANSI_BRIGHT_CYAN, ANSI_BOLD, force=True) if is_active else style(name_txt, ANSI_BRIGHT_WHITE, force=True)
    email_styled = style(f"{acc.email:<30}", ANSI_DIM, force=True) if not is_active else f"{acc.email:<30}"
    plan_styled = style(f"{acc.plan:<7}", ANSI_CYAN, force=True)
    badge = f" {style('ACTIVE', ANSI_GREEN, ANSI_BOLD, force=True)}" if is_active else ""
    return f"{dot} {name_styled} {email_styled} {plan_styled}{quota_col}{badge}"


def build_fzf_preview(acc: AccountInfo, is_active: bool, usage: UsageInfo | None = None) -> str:
    """Build ANSI-styled preview card for an account inside fzf."""
    status_badge = (
        style("● ACTIVE", ANSI_GREEN, ANSI_BOLD, force=True)
        if is_active
        else style("○ saved", ANSI_DIM, force=True)
    )
    expiry = format_expiry_remaining(acc.access_exp)
    expiry_styled = (
        style(expiry, ANSI_RED, ANSI_BOLD, force=True)
        if expiry == "Expired"
        else style(expiry, ANSI_GREEN, force=True)
        if expiry != "-"
        else "-"
    )
    lines = [
        f"{style('Account Profile', ANSI_BRIGHT_CYAN, ANSI_BOLD, force=True)}   {status_badge}",
        style("────────────────────────────────────", ANSI_DIM, force=True),
        f"{style('Profile   :', ANSI_DIM, force=True)} {style(acc.name, ANSI_BOLD, ANSI_BRIGHT_WHITE, force=True)}",
        f"{style('Email     :', ANSI_DIM, force=True)} {acc.email}",
        f"{style('Plan      :', ANSI_DIM, force=True)} {style(acc.plan, ANSI_CYAN, force=True)}",
        f"{style('Auth      :', ANSI_DIM, force=True)} {acc.auth_mode} ({acc.provenance})",
        f"{style('Token TTL :', ANSI_DIM, force=True)} {expiry_styled}",
        f"{style('Refreshed :', ANSI_DIM, force=True)} {format_last_refresh(acc.last_refresh)}",
        f"{style('Account ID:', ANSI_DIM, force=True)} {style(acc.account_id, ANSI_DIM, force=True)}",
    ]
    if usage is not None:
        lines.append("")
        lines.append(style("Usage Quota", ANSI_BRIGHT_CYAN, ANSI_BOLD, force=True))
        if usage.status in ("revoked", "expired"):
            lines.append(f"  {style(usage.status.upper(), ANSI_RED, ANSI_BOLD, force=True)} ({usage.detail})")
        else:
            p_bar = format_quota_bar(usage.primary_left, ansi=True)
            p_rst = format_duration_short(usage.primary_reset_sec)
            lines.append(f"  5h left : {p_bar}  {style(f'(resets {p_rst})', ANSI_DIM, force=True)}")
            if usage.secondary_left is not None:
                s_bar = format_quota_bar(usage.secondary_left, ansi=True)
                s_rst = format_duration_short(usage.secondary_reset_sec)
                lines.append(f"  7d left : {s_bar}  {style(f'(resets {s_rst})', ANSI_DIM, force=True)}")
    lines.extend([
        "",
        style("Shortcuts", ANSI_BRIGHT_CYAN, ANSI_BOLD, force=True),
        f"  {style('Enter', ANSI_BOLD, force=True)}   Switch & activate",
        f"  {style('Ctrl-A', ANSI_BOLD, force=True)}  Add new account (browser)",
        f"  {style('Ctrl-R', ANSI_BOLD, force=True)}  Re-authenticate selected",
        f"  {style('Ctrl-D', ANSI_BOLD, force=True)}  Remove selected",
        f"  {style('Esc', ANSI_BOLD, force=True)}     Cancel",
    ])
    return "\n".join(lines).replace("\n", "\\n")


def pick_with_fzf(
    accounts: list[AccountInfo],
    active: AccountInfo | None,
    active_name: str | None,
    usage_map: dict[str, UsageInfo] | None = None,
) -> str | None:
    """Show interactive fzf window and return chosen account name or action token."""
    lines = []
    for acc in accounts:
        is_active = acc.name == active_name
        usage = usage_map.get(acc.name) if usage_map else None
        display = format_row(acc, is_active, ansi=True, usage=usage)
        escaped_preview = build_fzf_preview(acc, is_active, usage=usage)
        lines.append(f"{acc.name}\t{display}\t{escaped_preview}")

    if active is not None and active_name is None:
        save_label = style(f"✦ + Save current login ({active.email})", ANSI_YELLOW, ANSI_BOLD, force=True)
        save_preview = (
            f"{style('Save Current Login', ANSI_YELLOW, ANSI_BOLD, force=True)}\n"
            f"{style('────────────────────────────────────', ANSI_DIM, force=True)}\n"
            f"Email : {active.email}\n"
            f"Plan  : {active.plan}\n"
            f"Auth  : {active.auth_mode}"
        ).replace("\n", "\\n")
        lines.append(f"{ACTION_SAVE_CURRENT}\t{save_label}\t{save_preview}")

    add_label = style("✦ + Add new account (browser login)", ANSI_GREEN, ANSI_BOLD, force=True)
    add_preview = (
        f"{style('Add New Account', ANSI_GREEN, ANSI_BOLD, force=True)}\n"
        f"{style('────────────────────────────────────', ANSI_DIM, force=True)}\n"
        "1. Preserves all existing accounts\n"
        "2. Opens browser OAuth (`codex login`)\n"
        "3. Auto-names from email & activates"
    ).replace("\n", "\\n")
    lines.append(f"{ACTION_ADD}\t{add_label}\t{add_preview}")

    check_label = style("✦   Check live token health (all)", ANSI_CYAN, force=True)
    check_preview = (
        f"{style('Live Health Check', ANSI_CYAN, ANSI_BOLD, force=True)}\n"
        f"{style('────────────────────────────────────', ANSI_DIM, force=True)}\n"
        "Checks every saved account against\n"
        "Codex API without changing active login."
    ).replace("\n", "\\n")
    lines.append(f"{ACTION_CHECK}\t{check_label}\t{check_preview}")

    cmd = [
        "fzf",
        "--ansi",
        "--delimiter=\t",
        "--with-nth=2",
        "--height=65%",
        "--min-height=16",
        "--layout=reverse",
        "--border=rounded",
        "--border-label= ⚡ Codex Account Switcher ",
        "--border-label-pos=3",
        "--padding=0,1",
        "--margin=1,2",
        "--info=inline-right",
        "--pointer=❯ ",
        "--prompt=  Search > ",
        "--header=Enter: switch  ·  Ctrl-A: add  ·  Ctrl-R: reauth  ·  Ctrl-D: remove  ·  Esc: quit",
        "--preview=printf '%b' {3}",
        "--preview-window=right:46%:wrap:border-rounded",
        "--preview-label= Account Details ",
        "--expect=ctrl-a,ctrl-r,ctrl-d",
        "--color=bg+:#1e293b,fg+:#f8fafc,hl:#38bdf8,hl+:#7dd3fc,border:#475569,label:#38bdf8,header:#94a3b8,prompt:#22d3ee,pointer:#22d3ee,info:#64748b,separator:#334155",
    ]
    try:
        proc = subprocess.run(
            cmd,
            input="\n".join(lines),
            text=True,
            stdout=subprocess.PIPE,
        )
    except (KeyboardInterrupt, OSError):
        return None
    if proc.returncode != 0 or not proc.stdout:
        return None

    out_lines = proc.stdout.splitlines()
    if len(out_lines) < 2:
        chosen = out_lines[0].split("\t", 1)[0] if out_lines else ""
        return chosen or None

    key = out_lines[0].strip()
    selected = out_lines[1].split("\t", 1)[0].strip()
    if key == "ctrl-a":
        return ACTION_ADD
    if key == "ctrl-r":
        if selected and not selected.startswith("__"):
            return f"{REAUTH_PREFIX}{selected}"
        return None
    if key == "ctrl-d":
        if selected and not selected.startswith("__"):
            return f"{DELETE_PREFIX}{selected}"
        return None
    return selected or None


def pick_with_prompt(
    accounts: list[AccountInfo],
    active: AccountInfo | None,
    active_name: str | None,
) -> str | None:
    """Fallback numbered selector when fzf is unavailable."""
    options: list[tuple[str, str]] = []
    for acc in accounts:
        options.append((acc.name, format_row(acc, acc.name == active_name)))
    if active is not None and active_name is None:
        options.append((ACTION_SAVE_CURRENT, f"  + Save current login ({active.email})"))
    options.append((ACTION_ADD, "  + Add new account (browser login)"))

    print("Codex accounts:")
    for idx, (_, label) in enumerate(options, start=1):
        print(f"  {idx}) {label}")
    try:
        raw = input("Select number (or Enter to cancel): ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return None
    if not raw:
        return None
    if raw.isdigit():
        idx = int(raw)
        if 1 <= idx <= len(options):
            return options[idx - 1][0]
    for acc in accounts:
        if acc.name == raw:
            return acc.name
    print(f"Invalid selection: {raw}", file=sys.stderr)
    return None


def prompt_profile_name(default_name: str) -> str | None:
    """Prompt user for a profile name with an auto-generated default (None if cancelled)."""
    while True:
        try:
            raw = input(f"Profile name [{default_name}]: ").strip()
        except EOFError:
            print()
            return default_name
        except KeyboardInterrupt:
            print()
            return None
        if not raw:
            return default_name
        try:
            return validate_name(raw)
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)


def interactive_pick(codex_home: Path | None = None) -> AccountInfo | None:
    """Open interactive picker window and switch/add/save the chosen account."""
    while True:
        sync_active_to_saved(codex_home, auto_save_unsaved=True)
        accounts = list_saved_accounts(codex_home)
        active = get_active_info(codex_home)
        active_name = find_active_saved_name(accounts, active)

        if shutil.which("fzf") and sys.stdin.isatty() and sys.stdout.isatty():
            usage_map = fetch_all_usage(accounts)
            chosen = pick_with_fzf(accounts, active, active_name, usage_map=usage_map)
        elif sys.stdin.isatty() and sys.stdout.isatty():
            chosen = pick_with_prompt(accounts, active, active_name)
        else:
            found = find_ancestor_wrapper_state(codex_home)
            thread_id = os.environ.get("CODEX_THREAD_ID", "")
            if found is not None and launch_popup_switcher(found[0], thread_id):
                print("Opened interactive Codex Account Switcher window.")
                return None
            cmd_list(codex_home)
            prefix = "!cs" if thread_id else "cs"
            print(f"\nNon-interactive shell. Switch with: {prefix} <name>  (or: {prefix} next)")
            return None

        if not chosen:
            return None

        if chosen == ACTION_CHECK:
            print()
            cmd_check(codex_home)
            try:
                input("\nPress Enter to return to switcher...")
            except (EOFError, KeyboardInterrupt):
                print()
                return None
            continue

        if chosen.startswith(DELETE_PREFIX):
            target = chosen[len(DELETE_PREFIX):]
            try:
                ans = input(f"Remove saved account '{target}'? [y/N]: ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                print()
                continue
            if ans in ("y", "yes"):
                remove_account(target, codex_home=codex_home)
                print(style(f"Removed '{target}'.", ANSI_YELLOW))
            continue

        if chosen.startswith(REAUTH_PREFIX):
            target = chosen[len(REAUTH_PREFIX):]
            if cmd_add(target, force=True, codex_home=codex_home) != 0:
                return None
            refreshed = list_saved_accounts(codex_home)
            for acc in refreshed:
                if acc.name == target:
                    return acc
            return get_active_info(codex_home)

        if chosen == ACTION_SAVE_CURRENT:
            if active is None:
                raise FileNotFoundError("No active auth.json found.")
            name = prompt_profile_name(derive_profile_name(active.email, codex_home=codex_home))
            if not name:
                print("Cancelled.", file=sys.stderr)
                return None
            info = save_account(name, codex_home=codex_home)
            print(f"Saved current login as '{info.name}' ({info.email}, {info.plan}).")
            return info

        if chosen == ACTION_ADD:
            if cmd_add(None, codex_home=codex_home) != 0:
                return None
            refreshed = list_saved_accounts(codex_home)
            new_active = get_active_info(codex_home)
            matched_name = find_active_saved_name(refreshed, new_active)
            if matched_name:
                for acc in refreshed:
                    if acc.name == matched_name:
                        return acc
            return new_active

        return switch_account(chosen, codex_home=codex_home)


def prepare_isolated_profile(name: str, codex_home: Path | None = None) -> Path:
    """Prepare an isolated CODEX_HOME directory for running <name> concurrently."""
    validate_name(name)
    home = codex_home or get_codex_home()
    saved_auth = get_accounts_dir(home) / f"{name}.json"
    if not saved_auth.exists():
        raise FileNotFoundError(f"Saved account '{name}' not found.")

    profile_dir = get_profiles_dir(home) / name
    ensure_secure_dir(profile_dir)

    data = read_json_file(saved_auth)
    atomic_write_secret(profile_dir / "auth.json", data, lock_path=profile_dir / "auth.json.lock")

    for shared_name in ("config.toml", "skills", "plugins"):
        src = home / shared_name
        dst = profile_dir / shared_name
        if src.exists() and not dst.exists():
            try:
                os.symlink(src, dst, target_is_directory=src.is_dir())
            except OSError:
                if src.is_dir():
                    shutil.copytree(src, dst, dirs_exist_ok=True)
                else:
                    shutil.copy2(src, dst)

    return profile_dir


def find_codex_binary() -> str | None:
    """Find the real codex binary, skipping this wrapper, Windows cmd shims, and Omarchy shims."""
    self_real = os.path.normcase(os.path.realpath(__file__))
    self_dir = os.path.normcase(os.path.realpath(Path(__file__).resolve().parent))
    skip_dirs = {
        os.path.normcase(os.path.realpath(Path.home() / ".local" / "bin")),
        os.path.normcase(os.path.realpath(Path(self_dir) / "bin")),
    }
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        skip_dirs.add(os.path.normcase(os.path.realpath(Path(local_app) / "codex-switch" / "bin")))

    path_dirs = os.environ.get("PATH", "").split(os.pathsep)
    for d in path_dirs:
        if not d or "/omarchy/agent-accounts/bin" in d.replace("\\", "/"):
            continue
        if os.path.normcase(os.path.realpath(d)) in skip_dirs:
            continue
        candidate = shutil.which("codex", path=d)
        if not candidate:
            continue
        cand_real = os.path.normcase(os.path.realpath(candidate))
        cand_parent = os.path.normcase(os.path.realpath(Path(candidate).resolve().parent))
        if cand_real != self_real and cand_parent not in skip_dirs:
            return candidate
    return None


def run_codex_cli(extra_args: list[str], env_override: dict[str, str] | None = None) -> int:
    """Execute the codex CLI binary."""
    codex_bin = find_codex_binary()
    if not codex_bin:
        print("Error: `codex` binary not found in PATH.", file=sys.stderr)
        return 127
    env = os.environ.copy()
    env.setdefault("CODEX_HOME", str(get_codex_home()))
    if env_override:
        env.update(env_override)
    try:
        if os.name == "nt":
            return subprocess.run([codex_bin, *extra_args], env=env, check=False).returncode
        os.execvpe(codex_bin, [codex_bin, *extra_args], env)
    except OSError as exc:
        print(f"Error: Failed to launch codex ({codex_bin}): {exc}", file=sys.stderr)
        return 1
    return 0


def cmd_list(codex_home: Path | None = None) -> int:
    """Print saved accounts."""
    sync_active_to_saved(codex_home, auto_save_unsaved=True)
    accounts = list_saved_accounts(codex_home)
    active = get_active_info(codex_home)
    active_name = find_active_saved_name(accounts, active)

    if not accounts:
        print("No saved accounts. Run `codex-switch add <name>` to add one.")
        return 0

    use_ansi = color_enabled()
    print(style(f"  {'NAME':<18} {'EMAIL':<32} {'PLAN':<10}", ANSI_DIM))
    print(style(f"  {'─' * 18} {'─' * 32} {'─' * 10}", ANSI_DIM))
    for acc in accounts:
        print(format_row(acc, acc.name == active_name, ansi=use_ansi))

    if active and active_name is None:
        print(f"\nNote: Current active login ({active.email}) is not saved yet.")
    return 0


def cmd_current(codex_home: Path | None = None) -> int:
    """Print active account details."""
    active = get_active_info(codex_home)
    if active is None:
        print("No active Codex login found.", file=sys.stderr)
        return 1
    accounts = list_saved_accounts(codex_home)
    matched = find_active_saved_name(accounts, active) or "(unsaved)"
    print(f"{style('Profile:', ANSI_DIM)}   {style(matched, ANSI_BRIGHT_CYAN, ANSI_BOLD)}")
    print(f"{style('Email:', ANSI_DIM)}     {active.email}")
    print(f"{style('Plan:', ANSI_DIM)}      {style(active.plan, ANSI_CYAN)}")
    print(f"{style('Auth mode:', ANSI_DIM)} {active.auth_mode} ({active.provenance})")
    print(f"{style('Token TTL:', ANSI_DIM)} {format_expiry_remaining(active.access_exp)}")
    try:
        usage = fetch_account_usage(read_json_file(active.path), timeout=3.5)
        if usage.primary_left is not None:
            p_bar = format_quota_bar(usage.primary_left, ansi=color_enabled())
            p_rst = format_duration_short(usage.primary_reset_sec)
            print(f"{style('5h Quota:', ANSI_DIM)}  {p_bar} (resets in {p_rst})")
        if usage.secondary_left is not None:
            s_bar = format_quota_bar(usage.secondary_left, ansi=color_enabled())
            s_rst = format_duration_short(usage.secondary_reset_sec)
            print(f"{style('7d Quota:', ANSI_DIM)}  {s_bar} (resets in {s_rst})")
    except Exception:
        pass
    print(f"{style('Account:', ANSI_DIM)}   {active.account_id}")
    print(f"{style('Refreshed:', ANSI_DIM)} {format_last_refresh(active.last_refresh)}")
    return 0


def cmd_add(name: str | None = None, force: bool = False, codex_home: Path | None = None) -> int:
    """Run browser `codex login` in an isolated CODEX_HOME (never revoking existing tokens) and save."""
    home = codex_home or get_codex_home()
    if name is not None:
        validate_name(name)
        dest = get_accounts_dir(home) / f"{name}.json"
        if dest.exists() and not force:
            print(f"Account '{name}' already exists. Pass --force to overwrite.", file=sys.stderr)
            return 1

    active = get_active_info(home)
    accounts = list_saved_accounts(home)
    if active is not None and find_active_saved_name(accounts, active) is None:
        backup_name = derive_profile_name(active.email, codex_home=home)
        save_account(backup_name, codex_home=home)
        print(f"Auto-saved current active login ({active.email}) as '{backup_name}'.")
    else:
        sync_active_to_saved(home)

    codex_bin = find_codex_binary()
    if not codex_bin:
        print("Error: `codex` binary not found in PATH.", file=sys.stderr)
        return 127

    with tempfile.TemporaryDirectory(prefix="codex-switch-login-") as tmp_dir:
        _chmod_if_posix(tmp_dir, 0o700)
        env = os.environ.copy()
        env["CODEX_HOME"] = tmp_dir
        # Login in isolated CODEX_HOME so `codex logout` is never called and prior tokens stay valid.
        print(style("Opening browser for Codex OAuth login... (Ctrl+C to cancel)", ANSI_CYAN))
        try:
            login_res = subprocess.run([codex_bin, "login"], env=env, check=False)
        except KeyboardInterrupt:
            print("\nLogin cancelled. Existing accounts unchanged.", file=sys.stderr)
            return 130
        except OSError as exc:
            print(f"Error: Could not start `codex login`: {exc}", file=sys.stderr)
            return 1
        if login_res.returncode != 0:
            print("`codex login` failed or was cancelled.", file=sys.stderr)
            return login_res.returncode

        tmp_auth = Path(tmp_dir) / "auth.json"
        if not tmp_auth.exists():
            print("Error: `codex login` finished but no auth.json was created.", file=sys.stderr)
            return 1

        new_data = read_json_file(tmp_auth)

    new_info = parse_auth_info("new", home / "auth.json", new_data)
    final_name = name or prompt_profile_name(derive_profile_name(new_info.email, codex_home=home))
    if not final_name:
        print("Cancelled. New account was not saved.", file=sys.stderr)
        return 130
    if name is None:
        validate_name(final_name)

    accounts_dir = get_accounts_dir(home)
    ensure_secure_dir(accounts_dir)
    dest = accounts_dir / f"{final_name}.json"
    if dest.exists() and not force:
        print(f"Account '{final_name}' already exists. Pass --force to overwrite.", file=sys.stderr)
        return 1

    atomic_write_secret(dest, new_data)
    atomic_write_secret(home / "auth.json", new_data, lock_path=home / "auth.json.lock")
    profile_dir = get_profiles_dir(home) / final_name
    if profile_dir.exists():
        atomic_write_secret(
            profile_dir / "auth.json", new_data, lock_path=profile_dir / "auth.json.lock"
        )
    restart_codex_daemon_if_running(home)
    saved = parse_auth_info(final_name, dest, new_data)
    print(f"Saved '{saved.name}' ({saved.email}, {saved.plan}) and set active.")
    return 0


def cmd_check(codex_home: Path | None = None) -> int:
    """Check live token health and remaining quota % for all saved accounts concurrently."""
    home = codex_home or get_codex_home()
    accounts = list_saved_accounts(home)
    if not accounts:
        print("No saved accounts. Run `codex-switch add <name>` to add one.")
        return 0

    active = get_active_info(home)
    active_name = find_active_saved_name(accounts, active)
    any_bad = False

    usage_map = fetch_all_usage(accounts)

    print(style(f"  {'NAME':<18} {'EMAIL':<28} {'STATUS':<10} {'5H LEFT':<9} {'7D LEFT':<9} {'TOKEN TTL':<12}", ANSI_DIM))
    print(style(f"  {'─' * 18} {'─' * 28} {'─' * 10} {'─' * 9} {'─' * 9} {'─' * 12}", ANSI_DIM))
    for acc in accounts:
        u = usage_map.get(acc.name, UsageInfo(status="unknown", detail="-"))
        is_active = acc.name == active_name
        marker = style("●", ANSI_GREEN, ANSI_BOLD) if is_active else style("○", ANSI_DIM)
        ttl = format_expiry_remaining(acc.access_exp)
        if u.status in ("valid", "api_key"):
            tag = style(f"{u.status.upper():<10}", ANSI_GREEN, ANSI_BOLD)
        elif u.status == "revoked":
            any_bad = True
            tag = style(f"{u.status.upper():<10}", ANSI_RED, ANSI_BOLD)
        elif u.status == "expired":
            any_bad = True
            tag = style(f"{u.status.upper():<10}", ANSI_YELLOW, ANSI_BOLD)
        else:
            tag = style(f"{u.status.upper():<10}", ANSI_DIM)

        def _pct(val: int | None) -> str:
            if val is None:
                return f"{'-':<9}"
            s = f"{val}%".ljust(9)
            if not color_enabled():
                return s
            col = ANSI_GREEN if val >= 50 else (ANSI_YELLOW if val >= 20 else ANSI_RED)
            return style(s, col, ANSI_BOLD)

        name_col = style(f"{acc.name:<18}", ANSI_BRIGHT_CYAN, ANSI_BOLD) if is_active else f"{acc.name:<18}"
        print(f"{marker} {name_col} {acc.email:<28} {tag} {_pct(u.primary_left)} {_pct(u.secondary_left)} {ttl:<12}")

    if any_bad:
        print("\nRe-authenticate any REVOKED/EXPIRED account without affecting others:")
        print("  codex-switch reauth <name>")
        return 1
    return 0


def warn_if_env_overrides_auth() -> None:
    """Warn if API key env vars are set, which cause Codex to ignore auth.json."""
    for var in ("OPENAI_API_KEY", "CODEX_API_KEY"):
        if os.environ.get(var):
            print(
                f"Warning: {var} is set in your shell and may override auth.json.",
                file=sys.stderr,
            )


def ensure_account_ready_after_switch(
    info: AccountInfo,
    verify: bool = True,
    codex_home: Path | None = None,
) -> tuple[AccountInfo, str]:
    """Verify switched account keys immediately and auto-reauth if revoked/expired.

    Returns (updated_info, status).
    """
    warn_if_env_overrides_auth()
    if not verify:
        return (info, "unchecked")

    data = read_json_file(info.path)
    status, detail = check_account_health(data)
    if status in ("revoked", "expired"):
        print(
            f"Account '{info.name}' ({info.email}) token is {status} ({detail}).",
            file=sys.stderr,
        )
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            print(f"Run `codex-switch reauth {info.name}` to sign in again.", file=sys.stderr)
            return (info, status)
        try:
            ans = input(f"Sign in to '{info.name}' in browser now? [Y/n]: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return (info, status)
        if ans in ("", "y", "yes"):
            if cmd_add(info.name, force=True, codex_home=codex_home) == 0:
                home = codex_home or get_codex_home()
                refreshed_path = get_accounts_dir(home) / f"{info.name}.json"
                refreshed_data = read_json_file(refreshed_path)
                new_status, _ = check_account_health(refreshed_data)
                return (parse_auth_info(info.name, refreshed_path, refreshed_data), new_status)
        return (info, status)

    return (info, status)


def has_session_rollout(codex_home: Path, thread_id: str) -> bool:
    """Return True if Codex has written a session rollout file for thread_id."""
    if not thread_id:
        return False
    sessions_dir = codex_home / "sessions"
    if not sessions_dir.exists():
        return False
    return any(sessions_dir.rglob(f"*{thread_id}.jsonl"))


def get_parent_pid_proc(pid: int) -> int | None:
    """Return parent PID cross-platform (Linux /proc, macOS ps, Windows Toolhelp32)."""
    stat_path = Path(f"/proc/{pid}/stat")
    if stat_path.exists():
        try:
            content = stat_path.read_text(encoding="utf-8", errors="ignore")
            rparen = content.rfind(")")
            if rparen != -1:
                fields = content[rparen + 2 :].split()
                if len(fields) >= 2:
                    return int(fields[1])
        except Exception:
            return None

    if os.name == "nt":
        try:
            class PROCESSENTRY32(ctypes.Structure):
                _fields_ = [
                    ("dwSize", ctypes.c_ulong),
                    ("cntUsage", ctypes.c_ulong),
                    ("th32ProcessID", ctypes.c_ulong),
                    ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
                    ("th32ModuleID", ctypes.c_ulong),
                    ("cntThreads", ctypes.c_ulong),
                    ("th32ParentProcessID", ctypes.c_ulong),
                    ("pcPriClassBase", ctypes.c_long),
                    ("dwFlags", ctypes.c_ulong),
                    ("szExeFile", ctypes.c_char * 260),
                ]

            k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            snap = k32.CreateToolhelp32Snapshot(0x00000002, 0)
            if snap == -1:
                return None
            try:
                entry = PROCESSENTRY32()
                entry.dwSize = ctypes.sizeof(PROCESSENTRY32)
                if k32.Process32First(snap, ctypes.byref(entry)):
                    while True:
                        if entry.th32ProcessID == pid:
                            return int(entry.th32ParentProcessID)
                        if not k32.Process32Next(snap, ctypes.byref(entry)):
                            break
            finally:
                k32.CloseHandle(snap)
        except Exception:
            return None
        return None

    try:
        res = subprocess.run(
            ["ps", "-o", "ppid=", "-p", str(pid)],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2,
            check=False,
        )
        raw = res.stdout.strip()
        return int(raw) if raw.isdigit() else None
    except Exception:
        return None


def is_pid_alive(pid: int) -> bool:
    """Return True if process <pid> exists."""
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            k32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
            handle = k32.OpenProcess(0x1000, False, pid)
            if not handle:
                return False
            try:
                code = ctypes.c_ulong()
                if k32.GetExitCodeProcess(handle, ctypes.byref(code)):
                    return code.value == 259  # STILL_ACTIVE
                return False
            finally:
                k32.CloseHandle(handle)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def find_ancestor_wrapper_state(codex_home: Path | None = None) -> tuple[int, dict[str, Any]] | None:
    """Find the active codex-switch wrapper state for the current Codex TUI session."""
    home = codex_home or get_codex_home()
    pid = os.getpid()
    seen: set[int] = set()
    while pid > 1 and pid not in seen:
        seen.add(pid)
        state_path = home / f".wrapper-{pid}.json"
        if state_path.exists():
            try:
                return (pid, read_json_file(state_path))
            except Exception:
                pass
        ppid = get_parent_pid_proc(pid)
        if not ppid:
            break
        pid = ppid

    # When Codex runs `!` commands via the background app-server daemon, the parent PID
    # is the daemon rather than the TUI process. Match live wrapper state by cwd/recency.
    if not os.environ.get("CODEX_THREAD_ID"):
        return None

    cwd = os.path.realpath(os.getcwd())
    candidates: list[tuple[bool, float, int, dict[str, Any]]] = []
    for state_path in home.glob(".wrapper-*.json"):
        try:
            state = read_json_file(state_path)
            codex_pid = int(state.get("codex_pid") or 0)
            if not is_pid_alive(codex_pid):
                state_path.unlink(missing_ok=True)
                continue
            state_cwd = os.path.realpath(str(state.get("cwd") or "")) if state.get("cwd") else ""
            started_at = float(state.get("started_at") or 0.0)
            candidates.append((state_cwd == cwd, started_at, codex_pid, state))
        except Exception:
            continue

    if not candidates:
        return None
    cwd_matches = [c for c in candidates if c[0]]
    pool = cwd_matches if cwd_matches else (candidates if len(candidates) == 1 else [])
    if not pool:
        return None
    pool.sort(key=lambda c: c[1], reverse=True)
    _, _, best_pid, best_state = pool[0]
    return (best_pid, best_state)


def request_codex_restart(
    codex_pid: int,
    thread_id: str,
    account_name: str,
    codex_home: Path | None = None,
) -> bool:
    """Signal the parent codex wrapper to restart Codex and resume thread_id."""
    home = codex_home or get_codex_home()
    state_path = home / f".wrapper-{codex_pid}.json"
    if not state_path.exists():
        return False
    try:
        state = read_json_file(state_path)
        restart_path = Path(str(state["restart_file"]))
        atomic_write_secret(
            restart_path,
            {"thread_id": thread_id, "account": account_name},
        )
        os.kill(codex_pid, signal.SIGTERM)
        return True
    except Exception:
        return False


def launch_popup_switcher(codex_pid: int, thread_id: str) -> bool:
    """Open an interactive terminal window running codex-switch for !cs inside Codex TUI."""
    self_cmd = shutil.which("codex-switch") or os.path.realpath(__file__)
    inner = [self_cmd, "pick", "--codex-pid", str(codex_pid), "--thread-id", thread_id]

    if sys.platform == "darwin":
        if not shutil.which("osascript"):
            return False
        quoted = " ".join(f'"{arg}"' for arg in inner)
        script = f'tell application "Terminal" to do script "{quoted}"'
        try:
            subprocess.Popen(
                ["osascript", "-e", script],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return True
        except Exception:
            return False

    if os.name == "nt":
        py_exe = sys.executable or "python"
        win_inner = [py_exe, os.path.realpath(__file__), "pick", "--codex-pid", str(codex_pid), "--thread-id", thread_id]
        if shutil.which("wt"):
            term_cmd = ["wt", "new-tab", "--title", "Codex Account Switcher", *win_inner]
        else:
            term_cmd = ["cmd", "/c", "start", "Codex Account Switcher", *win_inner]
        try:
            subprocess.Popen(
                term_cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except Exception:
            return False

    if not (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
        return False

    term_cmd: list[str] | None = None
    if shutil.which("xdg-terminal-exec"):
        term_cmd = ["xdg-terminal-exec", "--title=Codex Account Switcher", "--", *inner]
    else:
        for term, flag in (
            ("foot", "--title=Codex Account Switcher"),
            ("kitty", "--title=Codex Account Switcher"),
            ("alacritty", "-t"),
            ("ghostty", "-e"),
            ("wezterm", "start"),
        ):
            if shutil.which(term):
                if term == "alacritty":
                    term_cmd = [term, "-t", "Codex Account Switcher", "-e", *inner]
                elif term == "ghostty":
                    term_cmd = [term, "-e", *inner]
                elif term == "wezterm":
                    term_cmd = [term, "start", "--", *inner]
                else:
                    term_cmd = [term, flag, *inner]
                break

    if not term_cmd:
        return False

    try:
        subprocess.Popen(
            term_cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return True
    except Exception:
        return False


def maybe_trigger_attached_restart(
    info: AccountInfo,
    codex_pid: int | None = None,
    thread_id: str | None = None,
    codex_home: Path | None = None,
) -> bool:
    """If attached to an active Codex TUI wrapper, trigger immediate restart + resume."""
    home = codex_home or get_codex_home()
    target_pid = codex_pid
    target_thread = thread_id or os.environ.get("CODEX_THREAD_ID", "")
    if target_pid is None:
        found = find_ancestor_wrapper_state(home)
        if found is None:
            return False
        target_pid, _ = found

    if request_codex_restart(target_pid, target_thread, info.name, codex_home=home):
        print(f"Restarting Codex with '{info.name}' and resuming chat...")
        sys.stdout.flush()
        return True
    return False


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="codex-switch",
        description="Instant multi-account switcher for OpenAI Codex CLI.",
    )
    parser.add_argument("-V", "--version", action="version", version=f"%(prog)s {VERSION}")
    sub = parser.add_subparsers(dest="command")

    p_pick = sub.add_parser("pick", aliases=["p"], help="Open interactive account picker")
    p_pick.add_argument("-r", "--run", action="store_true", help="Launch codex after switching")
    p_pick.add_argument("--resume", action="store_true", help="Launch `codex resume --last` after switching")
    p_pick.add_argument("--no-check", action="store_true", help="Skip live token check after switching")
    p_pick.add_argument("--codex-pid", type=int, default=None, help=argparse.SUPPRESS)
    p_pick.add_argument("--thread-id", default="", help=argparse.SUPPRESS)

    p_save = sub.add_parser("save", aliases=["s"], help="Save current active login as <name>")
    p_save.add_argument("name", help="Profile label (e.g. work, personal, google1)")
    p_save.add_argument("-f", "--force", action="store_true", help="Overwrite if exists")

    p_add = sub.add_parser("add", aliases=["a"], help="Run `codex login` for a new account and save it")
    p_add.add_argument("name", nargs="?", default=None, help="Optional profile label (auto-derived from email if omitted)")
    p_add.add_argument("-f", "--force", action="store_true", help="Overwrite if exists")

    p_reauth = sub.add_parser("reauth", aliases=["refresh"], help="Re-authenticate a saved account in browser")
    p_reauth.add_argument("name", help="Saved profile name to re-authenticate")

    sub.add_parser("check", aliases=["doctor"], help="Check live token health for all saved accounts")

    p_use = sub.add_parser("use", aliases=["switch", "u"], help="Switch directly to <name>")
    p_use.add_argument("name", help="Saved profile name")
    p_use.add_argument("-r", "--run", action="store_true", help="Launch codex after switching")
    p_use.add_argument("--resume", action="store_true", help="Launch `codex resume --last` after switching")
    p_use.add_argument("--no-check", action="store_true", help="Skip live token check after switching")

    p_next = sub.add_parser("next", aliases=["cycle"], help="Cycle to the next saved account")
    p_next.add_argument("-r", "--run", action="store_true", help="Launch codex after switching")
    p_next.add_argument("--resume", action="store_true", help="Launch `codex resume --last` after switching")
    p_next.add_argument("--no-check", action="store_true", help="Skip live token check after switching")

    sub.add_parser("list", aliases=["ls"], help="List saved accounts")
    sub.add_parser("current", aliases=["whoami", "status"], help="Show active account info")

    p_rm = sub.add_parser("remove", aliases=["rm"], help="Delete a saved account")
    p_rm.add_argument("name", help="Saved profile name to delete")

    p_exec = sub.add_parser(
        "exec",
        aliases=["x"],
        help="Run codex in an isolated CODEX_HOME profile (allows concurrent accounts)",
    )
    p_exec.add_argument("name", help="Saved profile name")
    p_exec.add_argument("codex_args", nargs=argparse.REMAINDER, help="Args passed to codex")

    return parser


def restore_terminal_state(fd: int, saved_termios: list[Any] | None) -> None:
    """Restore terminal attributes and exit alt-screen after a child TUI terminates."""
    if termios is not None and saved_termios is not None:
        try:
            termios.tcsetattr(fd, termios.TCSADRAIN, saved_termios)
        except Exception:
            pass
    try:
        os.write(sys.stdout.fileno(), b"\x1b[?1049l\x1b[?25h\x1b[0m")
    except Exception:
        pass


def run_as_codex_wrapper(argv: list[str]) -> int:
    """Transparently wrap `codex` so it always uses the active `cs` account and supports hot restart."""
    passthru_cmds = {
        "login",
        "logout",
        "help",
        "--help",
        "-h",
        "--version",
        "-V",
        "completion",
        "doctor",
        "features",
        "update",
        "exec",
        "e",
        "review",
        "mcp",
        "plugin",
        "app-server",
        "remote-control",
        "sandbox",
        "debug",
        "queue",
        "archive",
        "delete",
        "unarchive",
        "migrate-rollouts",
        "migrate-nfs-db",
        "exec-server",
    }
    first = argv[0] if argv else ""
    home = get_codex_home()
    if first not in passthru_cmds:
        # Preserve any login done directly via `codex` so switching later never loses it.
        sync_active_to_saved(home, auto_save_unsaved=True)
        active = get_active_info(home)
        accounts = list_saved_accounts(home)
        if active is None and accounts and sys.stdin.isatty() and sys.stdout.isatty():
            picked = interactive_pick(home)
            if picked is None:
                return 1
            ensure_account_ready_after_switch(picked, verify=True, codex_home=home)
        elif active is not None and sys.stdin.isatty() and sys.stdout.isatty():
            matched = find_active_saved_name(accounts, active)
            if matched:
                saved_path = get_accounts_dir(home) / f"{matched}.json"
                info = parse_auth_info(matched, saved_path, read_json_file(saved_path))
                _, status = ensure_account_ready_after_switch(info, verify=True, codex_home=home)
                if status in ("revoked", "expired"):
                    return 1
        if daemon_is_stale_for_auth(home):
            restart_codex_daemon_if_running(home)

    if first in passthru_cmds or not (sys.stdin.isatty() and sys.stdout.isatty()):
        return run_codex_cli(argv)

    codex_bin = find_codex_binary()
    if not codex_bin:
        print("Error: `codex` binary not found in PATH.", file=sys.stderr)
        return 127

    env = os.environ.copy()
    env.setdefault("CODEX_HOME", str(home))
    current_args = list(argv)

    try:
        stdin_fd = sys.stdin.fileno()
        saved_termios = termios.tcgetattr(stdin_fd) if termios is not None else None
    except Exception:
        stdin_fd = -1
        saved_termios = None

    while True:
        if daemon_is_stale_for_auth(home):
            restart_codex_daemon_if_running(home)

        try:
            proc = subprocess.Popen([codex_bin, *current_args], env=env)
        except OSError as exc:
            print(f"Error: Failed to launch codex ({codex_bin}): {exc}", file=sys.stderr)
            return 1
        state_path = home / f".wrapper-{proc.pid}.json"
        restart_path = home / f".restart-{proc.pid}.json"
        restart_path.unlink(missing_ok=True)
        try:
            atomic_write_secret(
                state_path,
                {
                    "codex_pid": proc.pid,
                    "wrapper_pid": os.getpid(),
                    "cwd": os.getcwd(),
                    "started_at": time.time(),
                    "restart_file": str(restart_path),
                },
            )
            old_sigint = signal.signal(signal.SIGINT, signal.SIG_IGN)
            try:
                rc = proc.wait()
            finally:
                signal.signal(signal.SIGINT, old_sigint)
        finally:
            state_path.unlink(missing_ok=True)

        if not restart_path.exists():
            return rc

        try:
            restart_data = read_json_file(restart_path)
        except Exception:
            restart_data = {}
        restart_path.unlink(missing_ok=True)

        restore_terminal_state(stdin_fd, saved_termios)
        thread_id = str(restart_data.get("thread_id") or "")
        account = str(restart_data.get("account") or "")
        restart_codex_daemon_if_running(home)
        if thread_id and has_session_rollout(home, thread_id):
            current_args = ["resume", thread_id]
        else:
            current_args = []
        if account:
            print(f"\nSwitched to '{account}'. Restarting Codex...")


def next_account_name(codex_home: Path | None = None) -> str:
    """Return the next saved account name after the currently active one."""
    accounts = list_saved_accounts(codex_home)
    if not accounts:
        raise FileNotFoundError("No saved accounts. Run `codex-switch add <name>` first.")
    if len(accounts) == 1:
        return accounts[0].name
    active = get_active_info(codex_home)
    active_name = find_active_saved_name(accounts, active)
    names = [a.name for a in accounts]
    if active_name not in names:
        return names[0]
    idx = (names.index(active_name) + 1) % len(names)
    return names[idx]


def print_inside_codex_notice() -> None:
    """Remind user how to reload the new account when switching from inside Codex (!cs)."""
    thread_id = os.environ.get("CODEX_THREAD_ID")
    if thread_id:
        print(f"Exit Codex and run `codex resume {thread_id}` (or `codex`) to use the new account.")


KNOWN_SUBCOMMANDS = {
    "pick", "p",
    "save", "s",
    "add", "a",
    "reauth", "refresh",
    "check", "doctor",
    "use", "switch", "u",
    "next", "cycle",
    "list", "ls",
    "current", "whoami", "status",
    "remove", "rm",
    "exec", "x",
}


def normalize_argv(raw_argv: list[str]) -> list[str]:
    """Allow `cs <name>` shorthand for `cs use <name>`."""
    if raw_argv and not raw_argv[0].startswith("-") and raw_argv[0] not in KNOWN_SUBCOMMANDS:
        return ["use", *raw_argv]
    return raw_argv


def print_active_banner(info: AccountInfo, status: str) -> None:
    """Print crisp styled active account confirmation."""
    badge_color = ANSI_GREEN if status in ("valid", "api_key") else (ANSI_RED if status == "revoked" else ANSI_YELLOW)
    check = style("✓", ANSI_GREEN, ANSI_BOLD) if status in ("valid", "api_key", "unchecked") else style("!", ANSI_YELLOW, ANSI_BOLD)
    name_s = style(info.name, ANSI_BRIGHT_CYAN, ANSI_BOLD)
    badge = style(f"[{status.upper()}]", badge_color, ANSI_BOLD)
    print(f"{check} Active: {name_s} ({info.email} · {info.plan}) {badge}")


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    try:
        as_codex = os.environ.pop("CODEX_SWITCH_AS_CODEX", None) == "1"
        if as_codex or (argv is None and Path(sys.argv[0]).stem.lower() == "codex"):
            return run_as_codex_wrapper(sys.argv[1:] if argv is None else argv)

        raw_argv = sys.argv[1:] if argv is None else argv
        parser = build_parser()
        args = parser.parse_args(normalize_argv(raw_argv))

        cmd = args.command or "pick"

        if cmd in ("pick", "p"):
            info = interactive_pick()
            if info is None:
                return 0
            verify = not getattr(args, "no_check", False)
            info, status = ensure_account_ready_after_switch(info, verify=verify)
            print_active_banner(info, status)
            if status in ("revoked", "expired"):
                return 1
            if maybe_trigger_attached_restart(
                info,
                codex_pid=getattr(args, "codex_pid", None),
                thread_id=getattr(args, "thread_id", ""),
            ):
                return 0
            if getattr(args, "resume", False):
                return run_codex_cli(["resume", "--last"])
            if getattr(args, "run", False):
                return run_codex_cli([])
            return 0

        if cmd in ("save", "s"):
            info = save_account(args.name, force=args.force)
            print(f"Saved '{info.name}' ({info.email}, {info.plan}).")
            return 0

        if cmd in ("add", "a"):
            return cmd_add(args.name, force=args.force)

        if cmd in ("reauth", "refresh"):
            return cmd_add(args.name, force=True)

        if cmd in ("check", "doctor"):
            return cmd_check()

        if cmd in ("use", "switch", "u", "next", "cycle"):
            target_name = next_account_name() if cmd in ("next", "cycle") else args.name
            info = switch_account(target_name)
            info, status = ensure_account_ready_after_switch(info, verify=not args.no_check)
            print_active_banner(info, status)
            if status in ("revoked", "expired"):
                return 1
            if not maybe_trigger_attached_restart(info):
                print_inside_codex_notice()
            if args.resume:
                return run_codex_cli(["resume", "--last"])
            if args.run:
                return run_codex_cli([])
            return 0

        if cmd in ("list", "ls"):
            return cmd_list()

        if cmd in ("current", "whoami", "status"):
            return cmd_current()

        if cmd in ("remove", "rm"):
            remove_account(args.name)
            print(f"Removed saved account '{args.name}'.")
            return 0

        if cmd in ("exec", "x"):
            home = get_codex_home()
            saved_path = get_accounts_dir(home) / f"{args.name}.json"
            if not saved_path.exists():
                raise FileNotFoundError(f"Saved account '{args.name}' not found.")
            info = parse_auth_info(args.name, saved_path, read_json_file(saved_path))
            info, status = ensure_account_ready_after_switch(info, verify=True, codex_home=home)
            if status in ("revoked", "expired"):
                return 1
            profile_dir = prepare_isolated_profile(args.name, codex_home=home)
            extra = list(args.codex_args)
            if extra and extra[0] == "--":
                extra = extra[1:]
            return run_codex_cli(extra, env_override={"CODEX_HOME": str(profile_dir)})

        parser.print_help()
        return 1
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return 130
    except BrokenPipeError:
        return 0
    except (ValueError, FileNotFoundError, FileExistsError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
