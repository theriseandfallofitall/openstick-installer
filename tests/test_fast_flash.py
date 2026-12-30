"""Tests for the fast flash: what it leaves out, and that it notices bad writes. No device is used."""

import contextlib
import io
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from openstick import edl, edl_fast_helper, fast_flash

BLOCK, BLOCKS = 4096, 4096  # one 16 MB block group
MB = 1024 * 1024
START = 2 * MB


def small_ext4(used, incompat=0x42, free_error=0):
    """A one-group ext4: superblock, descriptor, maps and inode table in blocks 0-5, then `used`."""
    taken = set(range(6)) | set(used)
    fs = bytearray(BLOCK * BLOCKS)
    for block in used:
        fs[block * BLOCK : (block + 1) * BLOCK] = b"D" * BLOCK
    sb = bytearray(1024)
    for pos, value in ((4, BLOCKS), (12, BLOCKS - len(taken) + free_error), (24, 2), (32, 32768), (40, 32),
                       (76, 1), (96, incompat), (100, 0x3)):
        struct.pack_into("<I", sb, pos, value)
    struct.pack_into("<HH", sb, 56, 0xEF53, 1)
    struct.pack_into("<H", sb, 88, 256)
    fs[1024:2048] = sb
    struct.pack_into("<III", fs, BLOCK, 2, 3, 4)
    for block in taken:
        fs[2 * BLOCK + block // 8] |= 1 << block % 8
    return bytes(fs)


class FakeStick:
    """Stands in for bkerler/edl's firehose object. Starts full of old data."""

    def __init__(self, size, lose_write=None):
        self.flash, self.lose_write, self.writes = bytearray(os.urandom(MB) * (size // MB + 1))[:size], lose_write, 0

    def cmd_program_buffer(self, _lun, start, data, display=True):
        self.writes += 1
        if self.writes != self.lose_write:
            self.flash[start * 512 : start * 512 + len(data)] = data
        return True

    def cmd_read_buffer(self, _lun, start, count, display=True):
        return types.SimpleNamespace(data=self.flash[start * 512 : (start + count) * 512])


class FastFlashCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.image = Path(tmp.name) / "image.bin"

    def layout(self, fs, name="system", tail=0):
        """The file system between other data, with `tail` empty bytes after it in its partition."""
        self.image.write_bytes(bytes(START) + fs + bytes(tail) + b"E" * MB)
        return {name: {"byte_offset": START, "byte_size": len(fs) + tail}}

    def regions(self, gpt):
        return fast_flash.regions_to_write(self.image, gpt)

    def flash(self, regions, **kwargs):
        stick = FakeStick(self.image.stat().st_size, **kwargs)
        said = []
        ok = edl_fast_helper.transfer(stick, {"image": str(self.image), "regions": regions}, said.append)
        return ok, stick.flash, said


class TestPlan(FastFlashCase):
    def test_only_free_and_empty_space_is_left_out(self):
        used = [6, 1000, 3000]
        gpt = self.layout(small_ext4(used), tail=8 * MB)
        regions, names = self.regions(gpt)
        self.assertEqual(names, ["system"])
        self.assertLess(sum(c for _, c in regions) * 512, self.image.stat().st_size // 2)
        ok, flash, said = self.flash(regions)
        self.assertTrue(ok)
        self.assertEqual(said[-1], edl_fast_helper.DONE)
        image = self.image.read_bytes()
        for block in list(range(6)) + used:
            at = START + block * BLOCK
            self.assertEqual(flash[at : at + BLOCK], image[at : at + BLOCK], block)
        # Everything outside the file system's partition, and that partition's last part
        self.assertEqual(flash[:START], image[:START])
        self.assertEqual(flash[-2 * MB :], image[-2 * MB :])

    def test_used_blocks_of_zeros_are_written(self):
        fs = bytearray(small_ext4(range(6, 2048)))
        fs[6 * BLOCK : 2048 * BLOCK] = bytes(2042 * BLOCK)
        regions, _ = self.regions(self.layout(bytes(fs)))
        _, flash, _ = self.flash(regions)
        self.assertEqual(bytes(flash[START + 6 * BLOCK : START + 2048 * BLOCK]), bytes(2042 * BLOCK))

    def test_any_doubt_means_everything_is_written(self):
        cases = {
            "unfinished journal": (small_ext4([6], incompat=0x46), "system"),
            "free total differs": (small_ext4([6], free_error=1), "system"),
            "unknown feature": (small_ext4([6], incompat=0x42 | 0x10000), "system"),
            "calibration partition": (small_ext4([6]), "persist"),
            "not ext4": (bytes(BLOCK * BLOCKS), "system"),
        }
        for reason, (fs, name) in cases.items():
            with self.subTest(reason):
                self.assertEqual(self.regions(self.layout(fs, name)), ([(0, self.image.stat().st_size // 512)], []))

    @unittest.skipUnless(shutil.which("mke2fs") and shutil.which("e2fsck"), "needs e2fsprogs")
    def test_real_file_systems_pass_a_full_check(self):
        folder = self.image.parent / "files"
        folder.mkdir()
        for n in range(40):
            (folder / f"f{n}").write_bytes(os.urandom(50_000 * n) + bytes(300_000))
        fs = self.image.parent / "fs.img"
        for options in (["-O", "^metadata_csum,^64bit,uninit_bg"], ["-O", "metadata_csum,64bit"], ["-O", "^flex_bg"]):
            with self.subTest(options):
                fs.unlink(missing_ok=True)
                subprocess.run(["mke2fs", "-q", "-F", "-t", "ext4", *options, "-d", str(folder), str(fs), "600M"], check=True)
                regions, names = self.regions(self.layout(fs.read_bytes()))
                self.assertEqual(names, ["system"])
                ok, flash, _ = self.flash(regions)
                self.assertTrue(ok)
                fs.write_bytes(flash[START:-MB])
                check = subprocess.run(["e2fsck", "-fn", str(fs)], capture_output=True, text=True)
                self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
                for item in ("f0", "f7", "f39"):
                    out = self.image.parent / "out"
                    subprocess.run(["debugfs", "-R", f"dump /{item} {out}", str(fs)], check=True, capture_output=True)
                    self.assertEqual(out.read_bytes(), (folder / item).read_bytes())


class TestFlashing(FastFlashCase):
    def test_a_lost_write_is_noticed(self):
        ok, _, said = self.flash(self.regions(self.layout(small_ext4([6, 3000])))[0], lose_write=2)
        self.assertFalse(ok)
        self.assertIn("Error writing ", said[-1])
        self.assertNotIn(edl_fast_helper.DONE, said)

    def test_helper_runs_as_a_program_and_uses_the_edl_tool(self):
        # A stand-in for bkerler/edl, which writes to a file instead of a stick
        tool = self.image.parent / "tool"
        library = tool / "edlclient" / "Library"
        library.mkdir(parents=True)
        (library / "firehose_client.py").write_text("class firehose_client:\n    pass\n")
        (tool / "edl.py").write_text(
            "import sys, types\n"
            "from edlclient.Library.firehose_client import firehose_client\n"
            "args = sys.argv[1:]\n"
            "stick = bytearray(5 * 1024 * 1024)\n"
            "class Firehose:\n"
            "    def cmd_program_buffer(self, lun, start, data, display):\n"
            "        stick[start * 512 : start * 512 + len(data)] = data\n"
            "        return True\n"
            "    def cmd_read_buffer(self, lun, start, count, display):\n"
            "        return types.SimpleNamespace(data=stick[start * 512 : (start + count) * 512])\n"
            "class main:\n"
            "    def __init__(self, args, name):\n"
            "        self.ok = name == '__main__' and args[0] == 'wf'\n"
            "    def run(self):\n"
            "        client = firehose_client()\n"
            "        client.firehose = Firehose()\n"
            "        sys.exit(not (self.ok and client.handle_firehose('wf', {'<filename>': args[1]})))\n"
        )
        self.image.write_bytes(os.urandom(5 * MB))
        plan = self.image.parent / "plan.json"
        plan.write_text(json.dumps({"image": str(self.image), "regions": [[0, 2048], [4096, 2048]]}))
        result = subprocess.run(
            [sys.executable, edl_fast_helper.__file__, "wf", str(plan), "--memory=eMMC"],
            capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(tool)},
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(edl_fast_helper.DONE, result.stdout)
        self.assertEqual(edl.parse_edl_percent(result.stdout.splitlines()[0]), 25.0)

    def run_flash(self, helper, results):
        gpt = self.layout(small_ext4([6]))
        with patch.object(edl, "run_edl_command", side_effect=results) as run, \
                patch.object(edl, "parse_gpt_from_raw_image", return_value=gpt), \
                patch.object(edl, "check_image_fits", return_value=(True, "")), \
                patch.object(edl, "find_fast_flash_helper", return_value=helper), \
                patch.object(edl, "verify_flashed_image", return_value=True), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            ok = edl.flash_raw_emmc_via_edl(self.image, inject_calibration=False, device_sectors=1, fast=True)
        return ok, run.call_args_list

    def test_restarts_the_stick_only_after_success(self):
        ok, calls = self.run_flash(["helper"], [True, True])
        self.assertTrue(ok)
        self.assertEqual([c.args[0][0] for c in calls], ["wf", "reset"])
        self.assertEqual(calls[0].kwargs["must_say"], edl_fast_helper.DONE)
        ok, calls = self.run_flash(["helper"], [False])
        self.assertFalse(ok)
        self.assertEqual(len(calls), 1)

    def test_without_the_helper_it_is_a_full_flash(self):
        ok, calls = self.run_flash(None, [True, True])
        self.assertTrue(ok)
        self.assertEqual(calls[0].args[0], ["wf", str(self.image)])


if __name__ == "__main__":
    unittest.main()
