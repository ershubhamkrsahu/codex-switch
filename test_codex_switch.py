import base64
import io
import json
import os
import stat
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

import codex_switch as cs


def make_jwt(payload: dict) -> str:
    header = base64.urlsafe_b64encode(json.dumps({"alg": "none"}).encode()).decode().rstrip("=")
    body = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    return f"{header}.{body}.sig"


def make_auth(email: str, plan: str, account_id: str, owner_id: str) -> dict:
    id_token = make_jwt(
        {
            "email": email,
            "https://api.openai.com/auth": {
                "chatgpt_plan_type": plan,
                "chatgpt_account_id": account_id,
            },
        }
    )
    return {
        "auth_mode": "chatgpt",
        "OPENAI_API_KEY": None,
        "tokens": {
            "id_token": id_token,
            "access_token": "acc-secret",
            "refresh_token": "ref-secret",
            "oauth_provenance": "google",
            "login_owner_id": owner_id,
            "account_id": account_id,
        },
        "last_refresh": "2026-12-23T10:00:00Z",
    }


class TestCodexSwitch(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_validate_name_rejects_traversal(self) -> None:
        for bad in ("", ".", "..", "../evil", "a/b", "foo bar", "current", "active"):
            with self.assertRaises(ValueError):
                cs.validate_name(bad)
        self.assertEqual(cs.validate_name("work-1.google"), "work-1.google")

    def test_save_list_switch_and_permissions(self) -> None:
        auth1 = make_auth("work@example.com", "plus", "acc-1", "owner-1")
        auth2 = make_auth("personal@gmail.com", "free", "acc-2", "owner-2")

        cs.atomic_write_secret(self.home / "auth.json", auth1)
        saved1 = cs.save_account("work", codex_home=self.home)
        self.assertEqual(saved1.email, "work@example.com")
        self.assertEqual(saved1.plan, "plus")

        saved_mode = stat.S_IMODE((self.home / "accounts" / "work.json").stat().st_mode)
        self.assertEqual(saved_mode, 0o600)
        dir_mode = stat.S_IMODE((self.home / "accounts").stat().st_mode)
        self.assertEqual(dir_mode, 0o700)

        with self.assertRaises(FileExistsError):
            cs.save_account("work", force=False, codex_home=self.home)

        cs.atomic_write_secret(self.home / "auth.json", auth2)
        cs.save_account("personal", codex_home=self.home)

        accounts = cs.list_saved_accounts(codex_home=self.home)
        self.assertEqual([a.name for a in accounts], ["personal", "work"])

        active = cs.get_active_info(codex_home=self.home)
        self.assertEqual(cs.find_active_saved_name(accounts, active), "personal")

        switched = cs.switch_account("work", codex_home=self.home)
        self.assertEqual(switched.email, "work@example.com")

        active_after = cs.get_active_info(codex_home=self.home)
        self.assertEqual(cs.find_active_saved_name(accounts, active_after), "work")
        auth_mode = stat.S_IMODE((self.home / "auth.json").stat().st_mode)
        self.assertEqual(auth_mode, 0o600)

    def test_remove_account(self) -> None:
        auth1 = make_auth("work@example.com", "plus", "acc-1", "owner-1")
        cs.atomic_write_secret(self.home / "auth.json", auth1)
        cs.save_account("work", codex_home=self.home)
        cs.remove_account("work", codex_home=self.home)
        self.assertEqual(cs.list_saved_accounts(codex_home=self.home), [])
        with self.assertRaises(FileNotFoundError):
            cs.remove_account("work", codex_home=self.home)

    def test_isolated_profile_setup(self) -> None:
        auth1 = make_auth("work@example.com", "plus", "acc-1", "owner-1")
        cs.atomic_write_secret(self.home / "auth.json", auth1)
        (self.home / "config.toml").write_text("model = 'gpt-5'\n", encoding="utf-8")
        cs.save_account("work", codex_home=self.home)

        profile_dir = cs.prepare_isolated_profile("work", codex_home=self.home)
        self.assertTrue((profile_dir / "auth.json").exists())
        self.assertTrue((profile_dir / "config.toml").is_symlink())
        self.assertEqual(
            os.path.realpath(profile_dir / "config.toml"),
            os.path.realpath(self.home / "config.toml"),
        )


    def test_derive_profile_name_and_collisions(self) -> None:
        self.assertEqual(cs.derive_profile_name("user+work@gmail.com", codex_home=self.home), "user-work")
        auth1 = make_auth("user+work@gmail.com", "plus", "acc-1", "owner-1")
        cs.atomic_write_secret(self.home / "auth.json", auth1)
        cs.save_account("user-work", codex_home=self.home)
        self.assertEqual(cs.derive_profile_name("user+work@gmail.com", codex_home=self.home), "user-work-2")


    def test_switch_syncs_refreshed_tokens_back(self) -> None:
        auth1 = make_auth("work@example.com", "plus", "acc-1", "owner-1")
        auth2 = make_auth("personal@gmail.com", "free", "acc-2", "owner-2")

        cs.atomic_write_secret(self.home / "auth.json", auth1)
        cs.save_account("work", codex_home=self.home)
        cs.atomic_write_secret(self.home / "auth.json", auth2)
        cs.save_account("personal", codex_home=self.home)

        # Simulate Codex refreshing personal's tokens in active auth.json
        auth2_refreshed = make_auth("personal@gmail.com", "free", "acc-2", "owner-2")
        auth2_refreshed["tokens"]["refresh_token"] = "ref-rotated-new"
        cs.atomic_write_secret(self.home / "auth.json", auth2_refreshed)

        cs.switch_account("work", codex_home=self.home)
        saved_personal = cs.read_json_file(self.home / "accounts" / "personal.json")
        self.assertEqual(saved_personal["tokens"]["refresh_token"], "ref-rotated-new")

    def test_check_account_health(self) -> None:
        auth = make_auth("work@example.com", "plus", "acc-1", "owner-1")

        class FakeResp:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with patch("urllib.request.urlopen", return_value=FakeResp()):
            self.assertEqual(cs.check_account_health(auth), ("valid", "OK"))

        err = urllib.error.HTTPError(
            url="https://chatgpt.com",
            code=401,
            msg="Unauthorized",
            hdrs=None,
            fp=io.BytesIO(b'{"error":{"code":"token_revoked"}}'),
        )
        with patch("urllib.request.urlopen", side_effect=err):
            self.assertEqual(cs.check_account_health(auth), ("revoked", "token_revoked"))

    def test_switch_syncs_isolated_profile_and_handles_corrupt_active(self) -> None:
        auth1 = make_auth("work@example.com", "plus", "acc-1", "owner-1")
        cs.atomic_write_secret(self.home / "auth.json", auth1)
        cs.save_account("work", codex_home=self.home)
        profile_dir = cs.prepare_isolated_profile("work", codex_home=self.home)

        # Rotate token in saved account and corrupt active auth.json
        auth1_new = make_auth("work@example.com", "plus", "acc-1", "owner-1")
        auth1_new["tokens"]["refresh_token"] = "ref-updated"
        cs.atomic_write_secret(self.home / "accounts" / "work.json", auth1_new)
        (self.home / "auth.json").write_text("{corrupt", encoding="utf-8")

        info = cs.switch_account("work", codex_home=self.home)
        self.assertEqual(info.name, "work")
        synced_profile = cs.read_json_file(profile_dir / "auth.json")
        self.assertEqual(synced_profile["tokens"]["refresh_token"], "ref-updated")

    def test_ensure_account_ready_after_switch_non_tty_revoked(self) -> None:
        auth = make_auth("work@example.com", "plus", "acc-1", "owner-1")
        cs.atomic_write_secret(self.home / "auth.json", auth)
        info = cs.save_account("work", codex_home=self.home)
        err = urllib.error.HTTPError(
            url="https://chatgpt.com",
            code=401,
            msg="Unauthorized",
            hdrs=None,
            fp=io.BytesIO(b'{"error":{"code":"token_revoked"}}'),
        )
        with patch("urllib.request.urlopen", side_effect=err), patch("sys.stdin.isatty", return_value=False):
            _, status = cs.ensure_account_ready_after_switch(info, verify=True, codex_home=self.home)
            self.assertEqual(status, "revoked")

    def test_find_codex_binary_skips_local_bin_and_omarchy(self) -> None:
        fake_path = os.pathsep.join([
            str(Path.home() / ".local" / "bin"),
            "/home/legion/.local/state/omarchy/agent-accounts/bin",
            "/usr/bin",
        ])
        with patch.dict(os.environ, {"PATH": fake_path}), patch("shutil.which", return_value="/usr/bin/codex") as mock_which:
            res = cs.find_codex_binary()
            self.assertEqual(res, "/usr/bin/codex")
            mock_which.assert_called_once_with("codex", path="/usr/bin")

    def test_auto_save_unsaved_active_and_daemon_staleness(self) -> None:
        auth1 = make_auth("newuser@gmail.com", "plus", "acc-new", "owner-new")
        cs.atomic_write_secret(self.home / "auth.json", auth1)
        saved_name = cs.sync_active_to_saved(codex_home=self.home, auto_save_unsaved=True)
        self.assertEqual(saved_name, "newuser")
        self.assertTrue((self.home / "accounts" / "newuser.json").exists())

        daemon_dir = self.home / "app-server-daemon"
        daemon_dir.mkdir(parents=True)
        pid_file = daemon_dir / "daemon.pid"
        pid_file.write_text("12345", encoding="utf-8")
        # Make auth.json newer than daemon.pid
        now = pid_file.stat().st_mtime + 10
        os.utime(self.home / "auth.json", (now, now))
        self.assertTrue(cs.daemon_is_stale_for_auth(codex_home=self.home))

        with patch("codex_switch.find_codex_binary", return_value="/usr/bin/codex"), patch("subprocess.run") as mock_run:
            mock_run.return_value.returncode = 0
            self.assertTrue(cs.restart_codex_daemon_if_running(codex_home=self.home))
            mock_run.assert_called_once()

    def test_normalize_argv_and_next_account(self) -> None:
        self.assertEqual(cs.normalize_argv(["work"]), ["use", "work"])
        self.assertEqual(cs.normalize_argv(["work", "-r"]), ["use", "work", "-r"])
        self.assertEqual(cs.normalize_argv(["list"]), ["list"])
        self.assertEqual(cs.normalize_argv(["next"]), ["next"])
        self.assertEqual(cs.normalize_argv([]), [])

        auth1 = make_auth("a@example.com", "free", "acc-a", "owner-a")
        auth2 = make_auth("b@example.com", "free", "acc-b", "owner-b")
        cs.atomic_write_secret(self.home / "auth.json", auth1)
        cs.save_account("alpha", codex_home=self.home)
        cs.atomic_write_secret(self.home / "auth.json", auth2)
        cs.save_account("beta", codex_home=self.home)

        # Currently active is beta -> next wraps around to alpha
        self.assertEqual(cs.next_account_name(codex_home=self.home), "alpha")

    def test_non_tty_interactive_pick_does_not_hang_on_stdin(self) -> None:
        auth1 = make_auth("a@example.com", "free", "acc-a", "owner-a")
        cs.atomic_write_secret(self.home / "auth.json", auth1)
        cs.save_account("alpha", codex_home=self.home)
        with patch("sys.stdin.isatty", return_value=False), patch("sys.stdout.isatty", return_value=False):
            self.assertIsNone(cs.interactive_pick(codex_home=self.home))

    def test_attached_restart_and_session_rollout(self) -> None:
        tid = "01a2a323-7f5b-7803-a0ae-e944450d00e7"
        self.assertFalse(cs.has_session_rollout(self.home, tid))
        rollout_dir = self.home / "sessions" / "2026" / "12" / "23"
        rollout_dir.mkdir(parents=True)
        (rollout_dir / f"rollout-2026-12-23T19-12-23-{tid}.jsonl").write_text("{}\n", encoding="utf-8")
        self.assertTrue(cs.has_session_rollout(self.home, tid))

        codex_pid = 999999
        restart_file = self.home / f".restart-{codex_pid}.json"
        cs.atomic_write_secret(
            self.home / f".wrapper-{codex_pid}.json",
            {"codex_pid": codex_pid, "wrapper_pid": 888888, "restart_file": str(restart_file)},
        )
        with patch("os.kill") as mock_kill:
            self.assertTrue(cs.request_codex_restart(codex_pid, tid, "work", codex_home=self.home))
            mock_kill.assert_called_once()
        data = cs.read_json_file(restart_file)
        self.assertEqual(data["thread_id"], tid)
        self.assertEqual(data["account"], "work")

    def test_find_wrapper_state_via_cwd_for_daemon_child(self) -> None:
        live_pid = os.getpid()
        state_file = self.home / f".wrapper-{live_pid}.json"
        cs.atomic_write_secret(
            state_file,
            {
                "codex_pid": live_pid,
                "wrapper_pid": live_pid,
                "cwd": os.getcwd(),
                "started_at": 100.0,
                "restart_file": str(self.home / f".restart-{live_pid}.json"),
            },
        )
        with patch.dict(os.environ, {"CODEX_THREAD_ID": "tid-daemon"}):
            found = cs.find_ancestor_wrapper_state(codex_home=self.home)
            self.assertIsNotNone(found)
            assert found is not None
            self.assertEqual(found[0], live_pid)

    def test_launch_popup_switcher_builds_terminal_command(self) -> None:
        with (
            patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-1"}),
            patch("shutil.which", side_effect=lambda x: f"/usr/bin/{x}" if x in ("codex-switch", "xdg-terminal-exec") else None),
            patch("subprocess.Popen") as mock_popen,
        ):
            self.assertTrue(cs.launch_popup_switcher(4242, "tid-1"))
            cmd = mock_popen.call_args[0][0]
            self.assertEqual(cmd[0], "xdg-terminal-exec")
            self.assertIn("--codex-pid", cmd)
            self.assertIn("4242", cmd)
            self.assertIn("--thread-id", cmd)
            self.assertIn("tid-1", cmd)

    def test_graceful_errors_and_ctrl_c(self) -> None:
        with patch("codex_switch.find_codex_binary", return_value="/usr/bin/codex"), patch(
            "subprocess.run", side_effect=KeyboardInterrupt
        ):
            self.assertEqual(cs.cmd_add("work", codex_home=self.home), 130)

        with patch("codex_switch.interactive_pick", side_effect=KeyboardInterrupt):
            self.assertEqual(cs.main([]), 130)

        with patch("subprocess.run", side_effect=KeyboardInterrupt):
            self.assertIsNone(cs.pick_with_fzf([], None, None))

        bad_json = self.home / "bad.json"
        bad_json.write_text("{not json", encoding="utf-8")
        with self.assertRaises(ValueError):
            cs.read_json_file(bad_json)

        with patch("builtins.input", side_effect=["bad name", "good-name"]):
            self.assertEqual(cs.prompt_profile_name("fallback"), "good-name")

        with patch("builtins.input", side_effect=KeyboardInterrupt):
            self.assertIsNone(cs.prompt_profile_name("fallback"))

    def test_fzf_expect_shortcuts_and_expiry_formatting(self) -> None:
        self.assertEqual(cs.format_expiry_remaining(None), "-")
        self.assertEqual(cs.format_expiry_remaining(0), "Expired")

        auth = make_auth("a@example.com", "plus", "acc-a", "owner-a")
        cs.atomic_write_secret(self.home / "auth.json", auth)
        acc = cs.save_account("alpha", codex_home=self.home)

        fake_proc = unittest.mock.MagicMock(returncode=0)
        fake_proc.stdout = "\nalpha\tdisplay\tpreview\n"
        with patch("subprocess.run", return_value=fake_proc):
            self.assertEqual(cs.pick_with_fzf([acc], acc, "alpha"), "alpha")

        fake_proc.stdout = "ctrl-a\nalpha\tdisplay\tpreview\n"
        with patch("subprocess.run", return_value=fake_proc):
            self.assertEqual(cs.pick_with_fzf([acc], acc, "alpha"), cs.ACTION_ADD)

        fake_proc.stdout = "ctrl-r\nalpha\tdisplay\tpreview\n"
        with patch("subprocess.run", return_value=fake_proc):
            self.assertEqual(cs.pick_with_fzf([acc], acc, "alpha"), f"{cs.REAUTH_PREFIX}alpha")

        fake_proc.stdout = "ctrl-d\nalpha\tdisplay\tpreview\n"
        with patch("subprocess.run", return_value=fake_proc):
            self.assertEqual(cs.pick_with_fzf([acc], acc, "alpha"), f"{cs.DELETE_PREFIX}alpha")

    def test_fetch_account_usage_parses_quota_percentages(self) -> None:
        auth = make_auth("a@example.com", "plus", "acc-a", "owner-a")
        payload = json.dumps({
            "rate_limit": {
                "allowed": True,
                "primary_window": {"used_percent": 9, "reset_after_seconds": 17166},
                "secondary_window": {"used_percent": 50, "reset_after_seconds": 86400},
            }
        }).encode("utf-8")

        class FakeUsageResp:
            status = 200

            def read(self):
                return payload

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with patch("urllib.request.urlopen", return_value=FakeUsageResp()):
            usage = cs.fetch_account_usage(auth)
            self.assertEqual(usage.status, "valid")
            self.assertEqual(usage.primary_left, 91)
            self.assertEqual(usage.secondary_left, 50)
            self.assertEqual(cs.format_quota_bar(usage.primary_left), "[█████████░] 91%")
            self.assertIn("5h: 91%", cs.format_quota_compact(usage))
            self.assertIn("7d: 50%", cs.format_quota_compact(usage))

    def test_cross_platform_fallbacks(self) -> None:
        # Symlink OSError fallback copies file cleanly (Windows non-admin behavior)
        auth = make_auth("a@example.com", "plus", "acc-a", "owner-a")
        cs.atomic_write_secret(self.home / "auth.json", auth)
        (self.home / "config.toml").write_text("model = 'gpt-6'\n", encoding="utf-8")
        cs.save_account("alpha", codex_home=self.home)
        with patch("os.symlink", side_effect=OSError("privilege not held")):
            profile_dir = cs.prepare_isolated_profile("alpha", codex_home=self.home)
            self.assertTrue((profile_dir / "config.toml").exists())
            self.assertFalse((profile_dir / "config.toml").is_symlink())

        # macOS launch_popup_switcher uses osascript Terminal.app
        with (
            patch.object(cs.sys, "platform", "darwin"),
            patch("shutil.which", side_effect=lambda x: "/usr/bin/osascript" if x == "osascript" else "/usr/local/bin/codex-switch"),
            patch("subprocess.Popen") as mock_popen,
        ):
            self.assertTrue(cs.launch_popup_switcher(123, "tid-mac"))
            self.assertEqual(mock_popen.call_args[0][0][0], "osascript")

        # Windows launch_popup_switcher uses wt or cmd start
        with (
            patch.object(cs.sys, "platform", "win32"),
            patch.object(cs.os, "name", "nt"),
            patch("shutil.which", side_effect=lambda x: "wt.exe" if x == "wt" else None),
            patch("subprocess.Popen") as mock_popen,
        ):
            self.assertTrue(cs.launch_popup_switcher(123, "tid-win"))
            self.assertEqual(mock_popen.call_args[0][0][0], "wt")

        # Windows run_codex_cli uses subprocess.run rather than os.execvpe
        with (
            patch.object(cs.os, "name", "nt"),
            patch("codex_switch.get_codex_home", return_value=self.home),
            patch("codex_switch.find_codex_binary", return_value="C:\\codex\\codex.exe"),
            patch("subprocess.run") as mock_run,
        ):
            mock_run.return_value.returncode = 0
            self.assertEqual(cs.run_codex_cli(["--version"]), 0)
            mock_run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
