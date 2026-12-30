"""Tests for the setup that is chosen on the web flasher: the answers, the script on the stick, the image."""

import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path

from openstick.dongle_setup import SetupAnswers
from openstick import fast_flash
from tests import test_dongle_scripts as dongle
from tests import test_fast_flash as ext4

REPO = Path(__file__).resolve().parents[1]
CASES = json.loads((REPO / "tests" / "web" / "answers.json").read_text(encoding="utf-8"))
READY = b"OPENSTICK-SETUP-READY-1\n"
START = 2048 * 512


def load(name):
    spec = importlib.util.spec_from_file_location(name, REPO / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestAnswers(unittest.TestCase):
    def test_the_page_and_the_installer_give_the_same_lines(self):
        # tests/web/setup.test.js checks the same file against the page
        for case in CASES:
            self.assertEqual(SetupAnswers(**case["answers"]).to_lines(), case["lines"])


@unittest.skipUnless(shutil.which("node"), "needs Node.js")
class TestFreeSpace(unittest.TestCase):
    def test_the_page_and_the_installer_find_the_same_free_blocks(self):
        grouped = ext4.grouped_ext4()[0]
        cases = {"small": ext4.small_ext4({10, 4000}), "groups": grouped, "journal": ext4.small_ext4({10}, 0x46),
                 "wrong total": ext4.small_ext4({10}, free_error=1), "cut": grouped[:-4096], "none": bytes(8192)}
        code = ("import { freeBlocks } from './web/lib/freespace.js'; const parts = []; for await (const c of process.stdin) parts.push(c);"
                "const b = new Blob(parts); const r = await freeBlocks(b, 0, b.size); console.log(r ? r.size + ' ' + r.free.join('') : 'null')")
        understood = 0
        for name, fs in cases.items():
            done = subprocess.run(["node", "--input-type=module", "-e", code], input=fs, capture_output=True, cwd=REPO, timeout=60)
            layout = fast_flash.ext4_free_blocks(io.BytesIO(fs), 0, len(fs))
            understood += bool(layout)
            expected = f"{layout[0]} {''.join(map(str, layout[2]))}" if layout else "null"
            self.assertEqual(done.stdout.decode().strip(), expected, f"{name}: {done.stderr.decode()}")
        self.assertEqual(understood, 2)


@unittest.skipIf(sys.platform == "darwin", "the stick has GNU tools")
class TestOnTheStick(dongle.ScriptCase):
    def setUp(self):
        super().setUp()
        if os.name != "nt":
            for name in ("dd", "sha256sum"):
                (Path(self.tools) / name).symlink_to(shutil.which(name))
        root = self.root.as_posix()
        text = (REPO / "scripts" / "image" / "openstick-web-setup.sh").read_text(encoding="utf-8")
        text = re.sub(r"(?<![\w.$}/])/(?=(?:etc|var|run|sys|usr/local|dev/mmcblk0)\b)", lambda _: root + "/", text)
        left = re.search(r"(?<![\w.])/(etc|var|run|sys|usr/local|dev/mmcblk0)\b", text.replace(root, "FAKE"))
        self.assertIsNone(left, "a system path was not rewritten")
        self._write(self.work / "web-setup", text)
        state = self.state.as_posix()
        self.put("usr/local/lib/openstick-setup/detached.sh",
                 f'#!/bin/sh\necho "$@" >> {state}/runs\ncat > {state}/got\n'
                 f'echo "[-] Wi-Fi was not joined." > {root}/var/log/openstick-screen.log\nexit "$CODE"\n')
        self.stub("sync", ":")
        self.put("sys/class/net/usb0")
        # wlan0 appears after three seconds of waiting
        self.stub("sleep", f'echo >> {state}/slept; [ "$(wc -l < {state}/slept)" -lt 3 ] || : > {root}/sys/class/net/wlan0')
        self.env["CODE"] = "0"
        self.disk = self.root / "dev" / "mmcblk0"
        self.answers(CASES[0]["lines"].encode())

    def answers(self, lines, checksum=None):
        checksum = checksum or hashlib.sha256(lines).hexdigest()
        head = f"OPENSTICK-SETUP-1 {len(lines)} {checksum} 1767000000\n".encode().ljust(512, b"\0")
        self.disk.write_bytes(b"\x11" * START + (head + lines).ljust(8192, b"\0") + b"\x22" * 4096)

    def runs(self):
        path = self.state / "runs"
        return path.read_text().splitlines() if path.exists() else []

    def assert_erased(self):
        data = self.disk.read_bytes()
        self.assertEqual(data[START:START + 8192], READY.ljust(8192, b"\0"))
        self.assertEqual((data[:START], data[START + 8192:]), (b"\x11" * START, b"\x22" * 4096))
        self.assertFalse((self.root / "run/openstick-web-setup.answers").exists())
        self.assertFalse((self.root / "var/lib/openstick-web-setup.tries").exists())

    def test_answers_are_used_once_and_erased(self):
        for code in ("0", "3"):
            self.answers(CASES[0]["lines"].encode())
            done = self.script("web-setup", CODE=code)
            self.assertEqual(done.returncode, 0, done.output)
            self.assertEqual((self.state / "got").read_bytes(), CASES[0]["lines"].encode())
            self.assert_erased()
            self.assertNotIn("pass=word", done.output)
        self.assertEqual(self.runs(), ["setup-on-dongle.sh --answers 1767000000"] * 2)
        self.assertEqual(self.script("web-setup").returncode, 0)
        self.assertEqual(len(self.runs()), 2)
        self.assertFalse((self.root / "etc/motd.d/openstick-setup").exists())

    def test_a_stick_without_answers(self):
        for content in (b"", b"\0" * 8192, READY):
            self.disk.write_bytes(b"\0" * START + content)
            done = self.script("web-setup")
            self.assertEqual((done.returncode, done.output), (0, ""))
        self.assertEqual(self.runs(), [])

    def test_it_waits_for_the_network_devices(self):
        self.assertEqual(self.script("web-setup").returncode, 0)
        self.assertEqual(len(self.calls("sleep")), 3)
        self.assertEqual(self.calls("systemctl"), [["is-system-running", "--wait"]])

    def test_a_failure_is_told_at_the_next_login(self):
        self.assertEqual(self.script("web-setup", CODE="4").returncode, 1)
        self.assertIn("Wi-Fi was not joined.", self.read("etc/motd.d/openstick-setup"))
        self.assert_erased()

    def test_damaged_answers_change_nothing(self):
        self.answers(b"desktop=y\nend=1\n", "0" * 64)
        self.assertEqual(self.script("web-setup").returncode, 1)
        self.assertEqual(self.runs(), [])
        self.assert_erased()

    def test_interrupted_runs_are_tried_again_three_times(self):
        before = self.disk.read_bytes()
        # What a pulled plug leaves behind: the count, and the answers still in place
        self.put("var/lib/openstick-web-setup.tries", "2\n")
        self.disk.write_bytes(before)
        self.assertEqual(self.script("web-setup").returncode, 0)
        self.disk.write_bytes(before)
        self.put("var/lib/openstick-web-setup.tries", "3\n")
        self.assertEqual(self.script("web-setup").returncode, 1)
        self.assertEqual(len(self.runs()), 1)
        self.assert_erased()


class TestImage(dongle.ScriptCase):
    def test_the_setup_is_put_in_the_image(self):
        self._write(self.work / "install.sh", (REPO / "scripts/image/first-boot-install.sh").read_text(encoding="utf-8"))
        root = self.root.as_posix()
        if os.name != "nt":
            (Path(self.tools) / "ln").symlink_to(shutil.which("ln"))
        def run(command):
            return self.sh(["-c", f'set -eu; repo="{REPO.as_posix()}"; . ./install.sh; {command}'], MSYS="winsymlinks:lnk")
        done = run(f'install_web_setup "{root}"; install_web_setup "{root}"; check_web_setup "{root}"')
        self.assertEqual(done.returncode, 0, done.output)
        self.assertTrue((self.root / "usr/local/lib/openstick-setup/desktop/setup.sh").is_file())
        self.assertFalse((self.root / "usr/local/lib/openstick-setup/dongle").exists())
        done = run(f'rm "{root}/usr/local/sbin/openstick-web-setup"; check_web_setup "{root}"')
        self.assertEqual(done.returncode, 1)
        build = (REPO / "scripts" / "add_packages_to_rootfs.sh").read_text(encoding="utf-8")
        self.assertIn('\ninstall_web_setup "$root"\ncheck_web_setup "$root"\n', build)

    def test_the_image_says_that_it_can_set_itself_up(self):
        build = load("build_ufi003_image")
        script = (REPO / "scripts" / "image" / "openstick-web-setup.sh").read_bytes()
        self.assertIn(build.SETUP_READY, script)
        table = bytearray(34 * 512)
        struct.pack_into("<8s4sIIIQQQQ16sQII", table, 512, b"EFI PART", b"\0\0\1\0", 92, 0, 0, 1, 0, 34, 9000, b"d" * 16, 2, 128, 128)
        names = [*build.PARTITION_FILES]
        for i, name in enumerate(names):
            struct.pack_into("<16s16sQQQ72s", table, 1024 + i * 128, b"t" * 16, bytes([i + 1]) * 16, 4096 + i * 8, 4103 + i * 8, 0,
                             name.encode("utf-16le"))
        gpt, package, image = (self.work / n for n in ("gpt.bin", "package.zip", "image.bin"))
        gpt.write_bytes(table)
        # The word lies across two pieces of the file
        for rootfs, expected in ((b"x" * (build.CHUNK - 5) + script, READY), (b"y" * 5000, b"\0" * 24)):
            with zipfile.ZipFile(package, "w") as z:
                for name in build.PARTITION_FILES.values():
                    z.writestr(name, rootfs if name == "rootfs.img" else b"p" * 600)
            build.expand_rootfs_to_device = lambda *_: (True, "")
            build.build_image(package, gpt, image)
            self.assertEqual(image.read_bytes()[START:START + 24], expected)


if __name__ == "__main__":
    unittest.main()
