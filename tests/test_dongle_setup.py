import contextlib
import io
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from openstick import dongle_setup as ds

SAVED = "# Host 192.168.5.1 found: line 1 \n192.168.5.1 ssh-ed25519 OLDKEY\n"
SCANNED_NEW = "192.168.5.1 ssh-ed25519 NEWKEY\n"


class TestDongleSetup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        folder = self.root / "scripts" / "dongle"
        folder.mkdir(parents=True)
        (folder / "setup-on-dongle.sh").touch()

    def _run_setup(self, answers, stale, action=ds.run_reset, code=0):
        run = MagicMock(return_value=MagicMock(returncode=0, stdout=""))
        with patch.object(ds, "_reachable", return_value=True), \
             patch.object(ds.shutil, "which", return_value="ssh"), \
             patch.object(ds, "saved_host_key_is_stale", return_value=stale), \
             patch.object(ds.subprocess, "run", run), \
             patch.object(ds, "_run_on_dongle", return_value=code) as remote, \
             patch.object(ds.time, "sleep"), \
             patch("builtins.input", side_effect=answers), \
             contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(out):
            ok = action(self.root)
        return ok, [c.args[0] for c in run.call_args_list], [c.args[2] for c in remote.call_args_list]

    def _collect(self, inputs, secrets, names=()):
        with patch.object(ds.shutil, "which", return_value="ssh"), \
             patch.object(ds, "list_wifi_names", return_value=list(names)), \
             patch("builtins.input", side_effect=inputs), \
             patch.object(ds.getpass, "getpass", side_effect=secrets), \
             contextlib.redirect_stdout(io.StringIO()) as out:
            return ds.collect_answers(self.root), out.getvalue()

    def test_first_login_is_retried_after_a_flash(self):
        self.assertTrue(self._apply([255, 255, 0, 0, 3, 0])[0])

    def _apply(self, codes):
        answers = ds.SetupAnswers(ssid="My Wi-Fi", wifi_password="hunter22 x", login_password="s3cret", desktop=True)
        run = MagicMock(side_effect=[MagicMock(returncode=c, stdout="") for c in codes])
        with patch.object(ds, "_reachable", return_value=True), \
             patch.object(ds.time, "sleep"), \
             patch.object(ds.subprocess, "run", run), \
             contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(out):
            ok = ds.apply_answers(self.root, answers)
        return ok, run.call_args_list, out.getvalue()

    def test_stale_only_when_saved_key_differs(self):
        for saved, scanned, expected in (
            (SAVED, SCANNED_NEW, True),
            (SAVED, SAVED, False),
            ("", SCANNED_NEW, False),
            (SAVED, "", False),
        ):
            with patch.object(ds, "_run", side_effect=[saved, scanned]):
                self.assertEqual(ds.saved_host_key_is_stale("192.168.5.1"), expected)

    def test_changed_key_needs_confirmation(self):
        self.assertEqual(self._run_setup([""], True), (False, [], []))
        ok, cmds, remote = self._run_setup(["y", "y"], True)
        self.assertTrue(ok)
        self.assertEqual(cmds[0], ["ssh-keygen", "-R", "192.168.5.1"])
        self.assertEqual(remote, ["reset-on-dongle.sh --yes"])

    def test_waits_for_a_restarting_dongle(self):
        with patch.object(ds, "_reachable", side_effect=[False, False, True]), \
             patch.object(ds.time, "sleep"), contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(ds._wait_reachable("192.168.5.1"))
        with patch.object(ds, "_reachable", return_value=False), contextlib.redirect_stdout(io.StringIO()):
            self.assertFalse(ds._wait_reachable("192.168.5.1", timeout=0))

    def test_ctrl_c_at_a_question_stops_everything(self):
        with self.assertRaises(SystemExit):
            self._collect(["n", "n", "n", "0", KeyboardInterrupt()], [])

    def test_typo_is_not_taken_as_no(self):
        with patch("builtins.input", side_effect=["x", "y"]), contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(ds._confirm("Sure?", False))

    def test_slow_login_falls_back_to_typing_the_password(self):
        run = MagicMock(side_effect=[ds.subprocess.TimeoutExpired("ssh", 45), MagicMock(returncode=0), MagicMock(returncode=0)])
        with patch.object(ds.subprocess, "run", run), contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(ds._run_on_dongle(self.root, "192.168.5.1", "x.sh"), 0)
        self.assertIn("asked for twice", out.getvalue())

    def test_reset_needs_a_yes(self):
        self.assertEqual(self._run_setup([""], False), (False, [], []))
        self.assertFalse(self._run_setup(["y"], False, code=1)[0])

    def test_setup_uses_the_same_questions(self):
        ok, _, remote = self._run_setup(["n", "n", "n", "0", "n", "n"], False, action=ds.run_setup, code=3)
        self.assertTrue(ok)
        self.assertTrue(remote[0].startswith("setup-on-dongle.sh --answers "))

    def test_drive_name(self):
        for typed, expected in (([""], "OPENSTICK"), (["my stick"], "MY STICK"), (["far too long name", "a.b", "ok-1"], "OK-1")):
            got, _ = self._collect(["n", "n", "", ""] + typed + ["0", "n", "n"], [])
            self.assertEqual(got.drive_name, expected)
            self.assertIn(f"drive_name={expected}\n", got.to_lines())

    def test_collect_defaults(self):
        got, out = self._collect(["", "My Wi-Fi", "", "", "", "", "", "", "", ""],
                                 ["short", "long enough", "hotspot pw", "hotspot pw", "a", "b", "new", "new"])
        self.assertEqual(got, ds.SetupAnswers("My Wi-Fi", "long enough", "OpenStick", "hotspot pw", True, True, "OPENSTICK", False, "new", ["tools"]))
        for secret in ("long enough", "hotspot pw"):
            self.assertNotIn(secret, out + repr(got))

    def test_hotspot_name_and_password_are_checked(self):
        got, out = self._collect(["", "Home", "", "Home", "caf\u00e9", " Mine ", "n", "0", "n", "n"],
                                 ["", "short", "short", "openstick", "openstick", "good one", "good one"])
        self.assertEqual((got.rescue_ssid, got.rescue_password), ("Mine", "good one"))
        self.assertIn("rescue_ssid=Mine\nrescue_password=good one\n", got.to_lines())
        self.assertIn("Everyone knows", out)

    def test_wifi_is_picked_by_number(self):
        for typed, expected in ((["2"], "Two"), (["x", "9", "1"], "One"), (["0", "Hidden"], "Hidden")):
            got, _ = self._collect([""] + typed + ["n", "n", "0", "n", "n"], ["long enough"], names=["One", "Two"])
            self.assertEqual(got.ssid, expected)

    def test_windows_wifi_names(self):
        nearby = "Interface name : WiFi \n\nSSID 1 : Home: 2\n    Authentication : WPA2\nSSID 2 : \nSSID 3 : Cafe\n"
        saved = "Profiles on interface WiFi:\n\nUser profiles\n-----\n    All User Profile     : Cafe\n    All User Profile     : Home\n"
        with patch.object(ds.sys, "platform", "win32"):
            with patch.object(ds, "_run_utf8", return_value=nearby):
                self.assertEqual(ds.list_wifi_names(), ["Home: 2", "Cafe"])
            with patch.object(ds, "_run_utf8", side_effect=["Access is denied.", saved, "Network\nHome\n"]):
                self.assertEqual(ds.list_wifi_names(), ["Home", "Cafe"])

    def test_collect_all_no_skips_follow_up_questions(self):
        got, _ = self._collect(["n", "n", "n", "0", "n", "n"], [])
        self.assertEqual(got, ds.SetupAnswers())
        self.assertEqual(got.to_lines(), "desktop=n\nshare=n\nend=1\n")

    def test_extras(self):
        got, _ = self._collect(["n", "n", "", "n", "9", "3, 1 5", "n", "n"], ["share pw", "share pw"])
        self.assertEqual(got.extras, ["tools", "samba", "browser"])
        self.assertIn("extras=tools samba browser\nsamba_password=share pw\n", got.to_lines())
        self.assertNotIn("share pw", repr(got))
        # The browser needs the desktop
        got, _ = self._collect(["n", "n", "n", "5", "1", "n", "n"], [])
        self.assertEqual(got.extras, ["tools"])
        script = (Path(ds.__file__).parents[1] / "scripts/dongle/extras.sh").read_text(encoding="utf-8")
        for key, _ in ds.EXTRAS:
            self.assertIn(f"\nextra_{key}() {{", script)

    def test_archive_has_linux_line_endings_and_whole_pictures(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root) / "scripts/dongle/desktop"
            folder.mkdir(parents=True)
            (folder / "a").write_bytes(b"#!/bin/sh\r\ntrue\r\n")
            (folder / "b.png").write_bytes(b"\x89PNG\r\n")
            with tarfile.open(fileobj=io.BytesIO(ds._scripts_archive(Path(root)))) as tar:
                self.assertEqual(tar.extractfile("desktop/a").read(), b"#!/bin/sh\ntrue\n")
                self.assertEqual(tar.extractfile("desktop/b.png").read(), b"\x89PNG\r\n")

    def test_collect_without_scripts(self):
        with tempfile.TemporaryDirectory() as empty:
            self.assertIsNone(ds.collect_answers(Path(empty)))

    def test_apply_sends_secrets_on_stdin_only(self):
        ok, calls, out = self._apply([0, 0, 3, 0])
        self.assertTrue(ok)
        self.assertIn(b"ssid=My Wi-Fi\nwifi_password=hunter22 x\nlogin_password=s3cret\n", calls[2].kwargs["input"])
        shown = out + "".join(str(c.args) + str(c.kwargs.get("env", {}).get("SSH_ASKPASS")) for c in calls)
        for secret in ("hunter22", "s3cret"):
            self.assertNotIn(secret, shown)

    def test_apply_reports_failure(self):
        ok, _, out = self._apply([0, 0, 4, 0])
        self.assertFalse(ok)
        self.assertIn("--setup", out)
        self.assertFalse(self._apply([255] * 5 + [255, 0])[0])


if __name__ == "__main__":
    unittest.main()
