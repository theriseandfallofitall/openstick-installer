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
import time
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


def grouped_ext4():
    """A four-group ext4 as mke2fs makes it (64bit, flex_bg, uninit_bg): (bytes, blocks in use)."""
    per_group, blocks, inode_blocks = 2048, 3 * 2048 + 1024, 2
    bitmaps, inode_maps = range(2, 6), range(6, 10)
    # flex_bg puts every group's tables together, not in their own group: the last one is in group 2
    tables = (10, 12, 14, 2 * per_group + 100)
    data = {20, 1000, 3 * per_group + 7}
    backups = {per_group, per_group + 1, 3 * per_group, 3 * per_group + 1}
    used = {0, 1, *bitmaps, *inode_maps, *backups, *data}
    used |= {table + n for table in tables for n in range(inode_blocks)}
    fs = bytearray(BLOCK * blocks)
    for block in used:
        fs[block * BLOCK : (block + 1) * BLOCK] = b"D" * BLOCK
    sb = bytearray(1024)
    for pos, value in ((4, blocks), (12, blocks - len(used)), (24, 2), (32, per_group), (40, 32), (76, 1),
                       (96, 0x2 | 0x40 | 0x80 | 0x200), (100, 0x1 | 0x10)):
        struct.pack_into("<I", sb, pos, value)
    struct.pack_into("<HH", sb, 56, 0xEF53, 1)
    struct.pack_into("<H", sb, 88, 256)
    struct.pack_into("<H", sb, 254, 64)
    fs[1024:2048] = sb
    descriptors = bytearray(BLOCK)
    for group in range(4):
        struct.pack_into("<III", descriptors, group * 64, bitmaps[group], inode_maps[group], tables[group])
        bits = bytearray(BLOCK)
        for block in used:
            if group * per_group <= block < (group + 1) * per_group:
                bits[(block - group * per_group) // 8] |= 1 << block % 8
        if group in (1, 2):  # BLOCK_UNINIT: its map was never written, so it holds anything
            struct.pack_into("<H", descriptors, group * 64 + 18, 0x2)
            bits = b"\xff" * BLOCK
        fs[bitmaps[group] * BLOCK : (bitmaps[group] + 1) * BLOCK] = bits
    fs[BLOCK : 2 * BLOCK] = descriptors
    return bytes(fs), used


class FakeStick:
    """Stands in for bkerler/edl's firehose object. Starts full of old data."""

    def __init__(self, size, lose_write=None):
        self.flash, self.lose_write, self.writes = bytearray(os.urandom(MB) * (size // MB + 1))[:size], lose_write, 0

    def cmd_program_buffer(self, _lun, start, data, display=True):
        self.writes += 1
        if self.writes != self.lose_write:
            self.flash[start * 512 : start * 512 + len(data)] = data
        return True

    def cmd_read(self, _lun, start, count, filename, display=True):
        Path(filename).write_bytes(self.flash[start * 512 : (start + count) * 512])
        return True


class RejectsWrite(FakeStick):
    """A refused <program> command: edl logs it and still returns True."""

    def cmd_program_buffer(self, _lun, start, data, display=True):
        self.writes += 1
        self.error("Error:['ERROR: rejected']")
        return True


class RejectsRead(FakeStick):
    def cmd_read(self, _lun, start, count, filename, display=True):
        return b""


class ShortRead(FakeStick):
    def cmd_read(self, _lun, start, count, filename, display=True):
        return super().cmd_read(_lun, start, count - 1, filename)


class Stalls(FakeStick):
    """Reads like edl's: again and again until the data has come, which it never does."""

    def __init__(self, size):
        super().__init__(size)
        self.cdc = types.SimpleNamespace(read=lambda: b"", write=lambda data: True)

    def cmd_read(self, _lun, start, count, filename, display=True):
        while True:
            self.cdc.read()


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
        ok = edl_fast_helper.transfer(stick, {"image": str(self.image), "regions": regions}, str(self.image) + ".copy", said.append)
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

    def test_block_groups_are_read_as_the_file_system_means_them(self):
        fs, used = grouped_ext4()
        size, blocks, free = fast_flash.ext4_free_blocks(io.BytesIO(fs), 0, len(fs))
        self.assertEqual((size, blocks), (BLOCK, len(fs) // BLOCK))
        self.assertEqual({block for block in range(blocks) if not free[block]}, used)
        regions, names = self.regions(self.layout(fs))
        self.assertEqual(names, ["system"])
        ok, flash, _ = self.flash(regions)
        self.assertTrue(ok)
        for block in used:
            at = START + block * BLOCK
            self.assertEqual(flash[at : at + BLOCK], fs[block * BLOCK : (block + 1) * BLOCK], block)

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

    def transfer_to(self, kind, **kwargs):
        self.image.write_bytes(os.urandom(MB))
        said = []
        stick = kind(MB)
        ok = edl_fast_helper.transfer(stick, {"image": str(self.image), "regions": [[0, 2048]]}, str(self.image) + ".copy", said.append, **kwargs)
        self.assertFalse(ok)
        self.assertTrue(said[-1].startswith("Error writing sectors 0+2048"), said)
        self.assertNotIn(edl_fast_helper.DONE, said)
        return stick, said

    def test_a_rejected_write_stops_at_once(self):
        _, said = self.transfer_to(RejectsWrite)
        self.assertEqual(len(said), 1)
        self.assertIn("write failed", said[0])

    def test_a_rejected_or_short_read_is_a_failure(self):
        for kind in (RejectsRead, ShortRead):
            with self.subTest(kind.__name__):
                self.assertIn("check failed", self.transfer_to(kind)[1][-1])

    def test_a_stalled_stick_does_not_hang(self):
        began = time.monotonic()
        _, said = self.transfer_to(Stalls, stall_seconds=0.1)
        self.assertLess(time.monotonic() - began, 0.9)
        self.assertIn("no data from the stick", said[-1])

    def test_helper_runs_as_a_program_and_uses_the_edl_tool(self):
        # A stand-in for bkerler/edl, which writes to a file instead of a stick
        tool = self.image.parent / "tool"
        library = tool / "edlclient" / "Library"
        library.mkdir(parents=True)
        (library / "firehose_client.py").write_text("class firehose_client:\n    pass\n")
        (tool / "edl.py").write_text(
            "import sys\n"
            "from edlclient.Library.firehose_client import firehose_client\n"
            "args = sys.argv[1:]\n"
            "stick = bytearray(5 * 1024 * 1024)\n"
            "class Firehose:\n"
            "    def cmd_program_buffer(self, lun, start, data, display):\n"
            "        stick[start * 512 : start * 512 + len(data)] = data\n"
            "        return True\n"
            "    def cmd_read(self, lun, start, count, filename, display):\n"
            "        open(filename, 'wb').write(stick[start * 512 : (start + count) * 512])\n"
            "        return True\n"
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

    def run_flash(self, helper, results, fs=None):
        gpt = self.layout(fs or small_ext4([6]))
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

    def test_nothing_to_leave_out_is_a_full_flash(self):
        ok, calls = self.run_flash(["helper"], [True, True], fs=bytes(MB))
        self.assertTrue(ok)
        self.assertEqual(calls[0].args[0], ["wf", str(self.image)])
        self.assertNotIn("runner", calls[0].kwargs)

    def test_the_time_limit_grows_with_what_is_planned(self):
        image = types.SimpleNamespace(resolve=lambda: "x", stat=lambda: types.SimpleNamespace(st_size=0))
        for sectors, seconds in ((2048, 2400), (3909 * 10**6 // 512, 7817)):
            with patch.object(edl, "run_edl_command", return_value=True) as run, \
                    contextlib.redirect_stdout(io.StringIO()):
                edl._flash_fast(image, ["helper"], None, [(0, sectors)], ["system"])
            self.assertEqual(run.call_args.kwargs["timeout"], seconds)

    def test_without_the_helper_it_is_a_full_flash(self):
        ok, calls = self.run_flash(None, [True, True])
        self.assertTrue(ok)
        self.assertEqual(calls[0].args[0], ["wf", str(self.image)])


class TestEdlCommand(unittest.TestCase):
    def run_script(self, code, **kwargs):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "runner.py"
            script.write_text(code, encoding="utf-8")
            with patch.object(edl, "check_edl_usb_permissions", return_value=True), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                ok = edl.run_edl_command(["wf", "x"], runner=[sys.executable, str(script)], **kwargs)
        return ok, out.getvalue()

    def test_success_has_to_be_said(self):
        self.assertFalse(self.run_script("print('bye')", must_say=edl_fast_helper.DONE)[0])
        self.assertTrue(self.run_script(f"print({edl_fast_helper.DONE!r})", must_say=edl_fast_helper.DONE)[0])

    def test_the_reason_is_shown_even_if_edl_logs_something(self):
        ok, out = self.run_script("import sys; print('Error writing sectors 1+2 (why)'); sys.stderr.write('log')")
        self.assertFalse(ok)
        self.assertIn("Error writing sectors 1+2 (why)", out)

    def test_status_replaces_the_spinner_text(self):
        ok, out = self.run_script("import time; time.sleep(0.3)", status=("Checking 12 of 51", time.time() - 48))
        self.assertTrue(ok)
        self.assertIn("] Checking 12 of 51, 00:48 elapsed", out)
        self.assertNotIn("EDL", out)

    def test_the_check_counts_its_regions(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "image.bin"
            image.write_bytes(bytes(64 * 512))

            def read(args, **kwargs):
                Path(args[3]).write_bytes(bytes(int(args[2]) * 512))
                return True

            gpt = {"boot": {"start_sector": 40, "num_sectors": 8, "end_sector": 47}}
            with patch.object(edl, "run_edl_command", side_effect=read) as run, \
                    patch.object(edl, "parse_gpt_from_raw_image", return_value=gpt), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertTrue(edl.verify_flashed_image(image))
        statuses = [call.kwargs["status"] for call in run.call_args_list]
        self.assertEqual([text for text, _ in statuses], ["Checking 1 of 2", "Checking 2 of 2"])
        self.assertEqual(statuses[0][1], statuses[1][1])


if __name__ == "__main__":
    unittest.main()
