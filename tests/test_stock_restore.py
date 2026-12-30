"""Tests for choosing the backup that a stock restore flashes. Nothing here touches a device."""

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import main
from openstick import edl
from openstick.devices import get_device_by_id

MINE, OTHER = "860123456789014", "867530901234565"


class TestStockRestore(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.addCleanup(main.set_last_detected_imei, None)

    def backup(self, stamp, imei=None, stock=True):
        folder = self.root / "backups" / f"ufi003_{stamp}"
        folder.mkdir(parents=True)
        (folder / "full_emmc.bin").write_bytes(b"stock" if stock else b"linux")
        (folder / "backup_info.json").write_text(json.dumps({"imei": imei}), encoding="utf-8")
        return folder

    def restore(self, imei=None, answer="n", tty=True):
        """Returns the image that was flashed, or None."""
        main.set_last_detected_imei(imei)
        layout = lambda path: {"system": {}} if path.read_bytes() == b"stock" else {"rootfs": {}}
        with patch.object(main, "PROJECT_ROOT", self.root), \
                patch.object(main, "ensure_device_in_edl", return_value=True), \
                patch.object(edl, "resolve_loader", return_value=Path("loader")), \
                patch.object(edl, "parse_gpt_from_raw_image", side_effect=layout), \
                patch.object(edl, "_image_matches_gpt_size", return_value=(True, "")), \
                patch.object(edl, "_is_raw_image_sanitized", return_value=False), \
                patch.object(edl, "flash_raw_emmc_via_edl", return_value=True) as flash, \
                patch("sys.stdin") as stdin, patch("builtins.input", return_value=answer), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            stdin.isatty.return_value = tty
            ok = main.handle_stock_recovery(get_device_by_id("ufi003"))
        self.assertEqual(ok, flash.called)
        return flash.call_args.kwargs["image_path"].parent if flash.called else None

    def test_linux_backup_is_never_restored_as_stock(self):
        self.backup("20260101_000000", MINE, stock=False)
        self.assertIsNone(self.restore(MINE))
        stock = self.backup("20250101_000000", MINE)
        self.assertEqual(self.restore(MINE), stock)

    def test_another_sticks_backup_is_refused(self):
        self.backup("20260101_000000", OTHER)
        self.assertIsNone(self.restore(MINE, answer="y"))

    def test_own_older_backup_beats_another_sticks_newer_one(self):
        own = self.backup("20250101_000000", MINE)
        self.backup("20260101_000000", OTHER)
        self.assertEqual(self.restore(MINE), own)

    def test_unknown_origin_asks_first(self):
        backup = self.backup("20260101_000000", MINE)
        self.assertIsNone(self.restore(None, answer=""))
        self.assertEqual(self.restore(None, answer="y"), backup)


if __name__ == "__main__":
    unittest.main()
