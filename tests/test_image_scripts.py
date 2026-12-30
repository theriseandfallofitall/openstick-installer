"""Tests for the shell scripts in scripts/image/, run against stub commands in a fake root.

Like test_dongle_scripts.py: the original is never run, only a copy with the system paths
rewritten.
"""

import os
import re
import shutil
import unittest
from pathlib import Path

from tests import test_dongle_scripts as dongle

REPO = Path(__file__).resolve().parents[1]
IMAGE = REPO / "scripts" / "image"
SYSTEM_PATH = re.compile(r"(?<![\w.$}/])/(?=(?:etc|var|proc|usr/local)\b)")

MARKER = "etc/ssh/openstick-own-host-keys"
KEYS = tuple(f"etc/ssh/ssh_host_{kind}_key{end}" for kind in ("rsa", "ecdsa", "ed25519") for end in ("", ".pub"))
NEW_ID = "0123456789abcdef0123456789abcdef"
UUID = "01234567-89ab-cdef-0123-456789abcdef\n"
KEYGEN = r'''for kind in rsa ecdsa ed25519; do
    echo new > "$3/etc/ssh/ssh_host_${kind}_key"
    [ -z "$KEYGEN_FAIL" ] || exit 1
    echo new > "$3/etc/ssh/ssh_host_${kind}_key.pub"
done'''


class ImageCase(dongle.ScriptCase):
    def setUp(self):
        super().setUp()
        if os.name != "nt":
            (Path(self.tools) / "ln").symlink_to(shutil.which("ln"))
        text = (IMAGE / "openstick-first-boot.sh").read_text(encoding="utf-8")
        text = SYSTEM_PATH.sub(lambda _: self.root.as_posix() + "/", text)
        left = re.search(r"(?<![\w.])/(etc|var|proc)\b", text.replace(self.root.as_posix(), "FAKE"))
        self.assertIsNone(left, "a system path was not rewritten")
        self._write(self.work / "first-boot", text)
        self.env["KEYGEN_FAIL"] = ""
        self.stub("ssh-keygen", KEYGEN)
        # Records whether the marker was there, to show that it comes last
        self.stub("sync", f'[ -e "{self.root.as_posix()}/{MARKER}" ] && echo marked >> {self.state.as_posix()}/syncs '
                          f'|| echo unmarked >> {self.state.as_posix()}/syncs')
        for path in KEYS:
            self.put(path, "old\n")
        self.put("etc/machine-id", "f" * 32 + "\n")
        self.put("var/lib/dbus/machine-id", "f" * 32 + "\n")
        self.put("proc/sys/kernel/random/uuid", UUID)


class TestFirstBoot(ImageCase):
    def assert_own_identity(self):
        for path in KEYS:
            self.assertEqual(self.read(path), "new\n", path)
        self.assertEqual(self.read("etc/machine-id"), NEW_ID + "\n")
        self.assertEqual(self.read("var/lib/dbus/machine-id"), NEW_ID + "\n")
        self.assertTrue((self.root / MARKER).exists())
        self.assertFalse((self.root / "etc/ssh/openstick-new-keys").exists())
        self.assertFalse((self.root / "etc/machine-id.openstick").exists())

    def test_first_run(self):
        done = self.script("first-boot")
        self.assertEqual(done.returncode, 0, done.output)
        self.assert_own_identity()
        syncs = (self.state / "syncs").read_text().split()
        self.assertEqual(syncs[-1], "marked")
        self.assertEqual(set(syncs[:-1]), {"unmarked"})
        # No network, no services
        self.assertEqual({c[0] for c in self.calls()}, {"ssh-keygen", "sync"})

    def test_second_run_does_nothing(self):
        self.assertEqual(self.script("first-boot").returncode, 0)
        before, calls = self.snapshot(), len(self.calls())
        done = self.script("first-boot")
        self.assertEqual(done.returncode, 0, done.output)
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(len(self.calls()), calls)

    def test_keygen_failure_keeps_the_old_keys(self):
        done = self.script("first-boot", KEYGEN_FAIL="1")
        self.assertNotEqual(done.returncode, 0)
        for path in KEYS:
            self.assertEqual(self.read(path), "old\n", path)
        self.assertEqual(self.read("etc/machine-id"), "f" * 32 + "\n")
        self.assertFalse((self.root / MARKER).exists())
        # The next start makes it good
        self.assertEqual(self.script("first-boot", KEYGEN_FAIL="").returncode, 0)
        self.assert_own_identity()

    def test_after_an_interrupted_run(self):
        # Cut while moving: some keys moved, half-made files left behind, dbus link gone
        self.put(KEYS[0], "half\n")
        self.put("etc/ssh/openstick-new-keys/etc/ssh/ssh_host_dsa_key", "stale\n")
        self.put("etc/machine-id.openstick", "01")
        (self.root / "etc/machine-id.openstick").chmod(0o444)
        (self.root / "var/lib/dbus/machine-id").unlink()
        done = self.script("first-boot")
        self.assertEqual(done.returncode, 0, done.output)
        self.assert_own_identity()
        self.assertFalse((self.root / "etc/ssh/ssh_host_dsa_key").exists())

    def test_unusable_random_id_leaves_no_marker(self):
        self.put("proc/sys/kernel/random/uuid", "")
        self.assertNotEqual(self.script("first-boot").returncode, 0)
        self.assertEqual(self.read("etc/machine-id"), "f" * 32 + "\n")
        self.assertFalse((self.root / MARKER).exists())


class TestImageInstall(ImageCase):
    def run_shell(self, command):
        self._write(self.work / "install.sh", (IMAGE / "first-boot-install.sh").read_text(encoding="utf-8"))
        script = f'set -eu; repo="{REPO.as_posix()}"; . ./install.sh; {command}'
        # Git's sh on Windows copies instead of linking unless told otherwise
        return self.sh(["-c", script], MSYS="winsymlinks:lnk")

    def test_install_passes_the_check(self):
        self.put(MARKER)
        root = self.root.as_posix()
        done = self.run_shell(f'install_first_boot "{root}"; install_first_boot "{root}"; check_first_boot "{root}"')
        self.assertEqual(done.returncode, 0, done.output)

    def test_check_fails_when_something_is_missing(self):
        root = self.root.as_posix()
        for missing in ("usr/local/sbin/openstick-first-boot", "etc/systemd/system/openstick-first-boot.service",
                        "etc/systemd/system/multi-user.target.wants/openstick-first-boot.service"):
            done = self.run_shell(f'install_first_boot "{root}"; rm "{root}/{missing}"; check_first_boot "{root}"')
            self.assertEqual(done.returncode, 1, f"{missing}: {done.output}")

    def test_build_installs_and_checks(self):
        build = (REPO / "scripts" / "add_packages_to_rootfs.sh").read_text(encoding="utf-8")
        self.assertIn('\ninstall_first_boot "$root"\n', build)
        self.assertIn('\ncheck_first_boot "$root"\n', build)

    def test_unit(self):
        unit = (IMAGE / "openstick-first-boot.service").read_text(encoding="utf-8").splitlines()
        for line in ("Before=ssh.service sshd.service", f"ConditionPathExists=!/{MARKER}",
                     "ExecStart=/usr/local/sbin/openstick-first-boot", "WantedBy=multi-user.target"):
            self.assertIn(line, unit)
        for name in IMAGE.iterdir():
            self.assertNotIn(b"\r", name.read_bytes(), name.name)


if __name__ == "__main__":
    unittest.main()
