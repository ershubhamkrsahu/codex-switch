#!/usr/bin/env python3
"""Instant multi-account switcher for OpenAI Codex CLI."""

from __future__ import annotations

import argparse
import base64
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
RESERVED_NAMES = {".", "..", "current", "active", "default"}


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
    auth_claims = id_claims.get("https://api.openai.com/auth")
    if not isinstance(auth_claims, dict):
        auth_claims = {}

    email = str(id_claims.get("email") or "-")
    plan = str(auth_claims.get("chatgpt_plan_type") or "-")
    account_id = str(tokens.get("account_id") or auth_claims.get("chatgpt_account_id") or "-")
    login_owner_id = str(tokens.get("login_owner_id") or "-")

    if auth_mode == "api_key" or (auth_data.get("OPENAI_API_KEY") and not tokens):
        email = "API Key"
        plan = "api"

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
    )


def read_json_file(path: Path) -> dict[str, Any]:
    """Read and validate a JSON object file."""
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}")
    return data


def atomic_write_secret(dest: Path, data: dict[str, Any], lock_path: Path | None = None) -> None:
    """Atomically write JSON data to dest with 0600 permissions, optionally under flock."""
    dest.parent.mkdir(parents=True, exist_ok=True)

    def _write() -> None:
        fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.", dir=str(dest.parent))
        tmp_path = Path(tmp_name)
        try:
            os.chmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
                f.write("\n")
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, dest)
            os.chmod(dest, 0o600)
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            raise

    if lock_path is not None:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        with lock_path.open("a+", encoding="utf-8") as lock_file:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                _write()
            finally:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
    else:
        _write()


def ensure_secure_dir(path: Path) -> None:
    """Create directory if missing and enforce 0700 permissions."""
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, 0o700)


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


def switch_account(name: str, codex_home: Path | None = None) -> AccountInfo:
    """Switch active auth.json to the saved account <name>."""
    validate_name(name)
    home = codex_home or get_codex_home()
    src = get_accounts_dir(home) / f"{name}.json"
    if not src.exists():
        raise FileNotFoundError(f"Saved account '{name}' not found.")

    data = read_json_file(src)
    auth_path = home / "auth.json"
    lock_path = home / "auth.json.lock"
    atomic_write_secret(auth_path, data, lock_path=lock_path)
    return parse_auth_info(name, src, data)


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


def format_row(acc: AccountInfo, is_active: bool) -> str:
    """Format a single account row for display/picker."""
    marker = "*" if is_active else " "
    badge = " [ACTIVE]" if is_active else ""
    return f"{marker} {acc.name:<18} {acc.email:<32} {acc.plan:<10}{badge}"


def pick_with_fzf(accounts: list[AccountInfo], active_name: str | None) -> str | None:
    """Show interactive fzf window and return chosen account name or None."""
    lines = []
    for acc in accounts:
        is_active = acc.name == active_name
        display = format_row(acc, is_active)
        preview = (
            f"Profile:   {acc.name}\n"
            f"Email:     {acc.email}\n"
            f"Plan:      {acc.plan}\n"
            f"Auth mode: {acc.auth_mode}\n"
            f"Account:   {acc.account_id}\n"
            f"Refreshed: {format_last_refresh(acc.last_refresh)}\n"
            f"Status:    {'ACTIVE' if is_active else 'saved'}"
        )
        # Tab-separated: name \t display \t escaped preview
        escaped_preview = preview.replace("\n", "\\n")
        lines.append(f"{acc.name}\t{display}\t{escaped_preview}")

    cmd = [
        "fzf",
        "--delimiter=\t",
        "--with-nth=2",
        "--height=50%",
        "--min-height=14",
        "--layout=reverse",
        "--border=rounded",
        "--prompt=Codex Account > ",
        "--header=Select account to activate (Enter=switch, Esc=cancel)",
        "--preview=printf '%b' {3}",
        "--preview-window=right:42%:wrap",
    ]
    proc = subprocess.run(
        cmd,
        input="\n".join(lines),
        text=True,
        stdout=subprocess.PIPE,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        return None
    return proc.stdout.strip().split("\t", 1)[0]


def pick_with_prompt(accounts: list[AccountInfo], active_name: str | None) -> str | None:
    """Fallback numbered selector when fzf is unavailable."""
    print("Saved Codex accounts:")
    for idx, acc in enumerate(accounts, start=1):
        print(f"  {idx}) {format_row(acc, acc.name == active_name)}")
    try:
        raw = input("Select number (or Enter to cancel): ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return None
    if not raw:
        return None
    if raw.isdigit():
        idx = int(raw)
        if 1 <= idx <= len(accounts):
            return accounts[idx - 1].name
    for acc in accounts:
        if acc.name == raw:
            return acc.name
    print(f"Invalid selection: {raw}", file=sys.stderr)
    return None


def interactive_pick(codex_home: Path | None = None) -> AccountInfo | None:
    """Open interactive picker window and switch to the chosen account."""
    accounts = list_saved_accounts(codex_home)
    if not accounts:
        print(
            "No saved accounts yet. Save your current one with:\n"
            "  codex-switch save <name>",
            file=sys.stderr,
        )
        return None

    active = get_active_info(codex_home)
    active_name = find_active_saved_name(accounts, active)

    if shutil.which("fzf") and sys.stdin.isatty() and sys.stdout.isatty():
        chosen = pick_with_fzf(accounts, active_name)
    else:
        chosen = pick_with_prompt(accounts, active_name)

    if not chosen:
        return None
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
            os.symlink(src, dst)

    return profile_dir


def run_codex_cli(extra_args: list[str], env_override: dict[str, str] | None = None) -> int:
    """Execute the codex CLI binary."""
    codex_bin = shutil.which("codex")
    if not codex_bin:
        print("Error: `codex` binary not found in PATH.", file=sys.stderr)
        return 127
    env = os.environ.copy()
    if env_override:
        env.update(env_override)
    os.execvpe(codex_bin, [codex_bin, *extra_args], env)
    return 0


def cmd_list(codex_home: Path | None = None) -> int:
    """Print saved accounts."""
    accounts = list_saved_accounts(codex_home)
    active = get_active_info(codex_home)
    active_name = find_active_saved_name(accounts, active)

    if not accounts:
        print("No saved accounts. Run `codex-switch save <name>` to save current login.")
        return 0

    print(f"  {'NAME':<18} {'EMAIL':<32} {'PLAN':<10}")
    print(f"  {'-' * 18} {'-' * 32} {'-' * 10}")
    for acc in accounts:
        print(format_row(acc, acc.name == active_name))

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
    print(f"Profile:   {matched}")
    print(f"Email:     {active.email}")
    print(f"Plan:      {active.plan}")
    print(f"Auth mode: {active.auth_mode}")
    print(f"Account:   {active.account_id}")
    print(f"Refreshed: {format_last_refresh(active.last_refresh)}")
    return 0


def cmd_add(name: str, force: bool = False, codex_home: Path | None = None) -> int:
    """Log out, trigger interactive `codex login`, and save under <name>."""
    validate_name(name)
    home = codex_home or get_codex_home()
    dest = get_accounts_dir(home) / f"{name}.json"
    if dest.exists() and not force:
        print(f"Account '{name}' already exists. Pass --force to overwrite.", file=sys.stderr)
        return 1

    active = get_active_info(home)
    accounts = list_saved_accounts(home)
    if active is not None and find_active_saved_name(accounts, active) is None:
        print(
            f"Warning: Current active account ({active.email}) is unsaved.\n"
            "Save it first with `codex-switch save <other-name>` if you want to keep it.",
            file=sys.stderr,
        )

    codex_bin = shutil.which("codex")
    if not codex_bin:
        print("Error: `codex` binary not found in PATH.", file=sys.stderr)
        return 127

    subprocess.run([codex_bin, "logout"], check=False)
    login_res = subprocess.run([codex_bin, "login"], check=False)
    if login_res.returncode != 0:
        print("`codex login` failed or was cancelled.", file=sys.stderr)
        return login_res.returncode

    info = save_account(name, force=force, codex_home=home)
    print(f"Saved '{info.name}' ({info.email}, {info.plan}) and set active.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="codex-switch",
        description="Instant multi-account switcher for OpenAI Codex CLI.",
    )
    sub = parser.add_subparsers(dest="command")

    p_pick = sub.add_parser("pick", aliases=["p"], help="Open interactive account picker")
    p_pick.add_argument("-r", "--run", action="store_true", help="Launch codex after switching")
    p_pick.add_argument("--resume", action="store_true", help="Launch `codex resume --last` after switching")

    p_save = sub.add_parser("save", aliases=["s"], help="Save current active login as <name>")
    p_save.add_argument("name", help="Profile label (e.g. work, personal, google1)")
    p_save.add_argument("-f", "--force", action="store_true", help="Overwrite if exists")

    p_add = sub.add_parser("add", aliases=["a"], help="Run `codex login` for a new account and save it")
    p_add.add_argument("name", help="Profile label for the new account")
    p_add.add_argument("-f", "--force", action="store_true", help="Overwrite if exists")

    p_use = sub.add_parser("use", aliases=["switch", "u"], help="Switch directly to <name>")
    p_use.add_argument("name", help="Saved profile name")
    p_use.add_argument("-r", "--run", action="store_true", help="Launch codex after switching")
    p_use.add_argument("--resume", action="store_true", help="Launch `codex resume --last` after switching")

    sub.add_parser("list", aliases=["ls"], help="List saved accounts")
    sub.add_parser("current", aliases=["whoami"], help="Show active account info")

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


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        cmd = args.command or "pick"

        if cmd in ("pick", "p"):
            info = interactive_pick()
            if info is None:
                return 0
            print(f"Switched to '{info.name}' ({info.email}, {info.plan}).")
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

        if cmd in ("use", "switch", "u"):
            info = switch_account(args.name)
            print(f"Switched to '{info.name}' ({info.email}, {info.plan}).")
            if args.resume:
                return run_codex_cli(["resume", "--last"])
            if args.run:
                return run_codex_cli([])
            return 0

        if cmd in ("list", "ls"):
            return cmd_list()

        if cmd in ("current", "whoami"):
            return cmd_current()

        if cmd in ("remove", "rm"):
            remove_account(args.name)
            print(f"Removed saved account '{args.name}'.")
            return 0

        if cmd in ("exec", "x"):
            profile_dir = prepare_isolated_profile(args.name)
            extra = list(args.codex_args)
            if extra and extra[0] == "--":
                extra = extra[1:]
            return run_codex_cli(extra, env_override={"CODEX_HOME": str(profile_dir)})

        parser.print_help()
        return 1
    except (ValueError, FileNotFoundError, FileExistsError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
