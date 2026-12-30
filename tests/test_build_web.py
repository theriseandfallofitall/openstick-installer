"""Tests for scripts/build_web.py."""

import hashlib
import importlib.util
import json
import re
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("build_web", ROOT / "scripts" / "build_web.py")
build_web = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_web)


class TestBuildWeb(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def test_every_local_file_of_the_page_is_there(self):
        out = self.tmp / "web"
        build_web.build(out)
        build_web.build(out)  # over an older one
        page = (out / "index.html").read_text(encoding="utf-8")
        links = [u for u in re.findall(r'(?:src|href)="([^"]+)"', page) if "://" not in u and not u.startswith("#")]
        self.assertIn("app.js", links)
        for link in [*links, "loader.mbn", "lib/flasher.js"]:
            self.assertTrue((out / link).is_file(), link)

    def test_parts_make_the_image_again(self):
        image = self.tmp / "image.zip"
        image.write_bytes(bytes(range(250)))
        manifest = build_web.split_image(image, self.tmp / "parts", part_size=100)
        self.assertEqual(manifest, json.loads((self.tmp / "parts" / "manifest.json").read_text(encoding="utf-8")))
        data = [(self.tmp / "parts" / p["file"]).read_bytes() for p in manifest["parts"]]
        self.assertEqual([len(d) for d in data], [100, 100, 50])
        self.assertEqual(b"".join(data), image.read_bytes())
        self.assertEqual(manifest["size"], 250)
        self.assertEqual([hashlib.sha256(d).hexdigest() for d in data], [p["sha256"] for p in manifest["parts"]])

    def test_another_folder_is_never_replaced(self):
        (self.tmp / "mine.txt").write_text("x", encoding="utf-8")
        with self.assertRaises(ValueError):
            build_web.build(self.tmp)
        self.assertTrue((self.tmp / "mine.txt").is_file())
