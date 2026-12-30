import contextlib
import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from openstick import releases


class TestExtraction(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.zip = self.root / "openstick-ufi003-linux.zip"
        with zipfile.ZipFile(self.zip, "w") as z:
            z.writestr("full_emmc.bin", b"x" * 3_000_000)

    def _extract(self):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return releases.extract_local_release_zip(self.zip, self.root)

    def test_interrupted_extraction_is_not_reused(self):
        original = zipfile.ZipExtFile.read
        calls = []

        def interrupted(stream, *args):
            calls.append(1)
            if len(calls) == 2:
                raise KeyboardInterrupt
            return original(stream, *args)

        with patch.object(zipfile.ZipExtFile, "read", interrupted), self.assertRaises(KeyboardInterrupt):
            self._extract()
        ok, folder = self._extract()
        self.assertTrue(ok)
        self.assertEqual((folder / "full_emmc.bin").stat().st_size, 3_000_000)
        self.assertFalse(list(folder.parent.glob("*.part")))

    def test_path_outside_the_folder_is_refused(self):
        with zipfile.ZipFile(self.zip, "w") as z:
            z.writestr("../evil.bin", b"x")
        self.assertFalse(self._extract()[0])

    def test_original_image_is_never_used_when_copying_fails(self):
        image = self.root / "mine.bin"
        image.write_bytes(b"x")
        with patch.object(releases.shutil, "copyfile", side_effect=OSError("disk full")), \
             contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(releases.prepare_custom_raw_image(image, self.root), (False, None))

    def test_same_tag_and_name_in_two_repos_are_different_images(self):
        def download(url, path, **_):
            path.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(path, "w") as z:
                z.writestr("full_emmc.bin", url)
            return True

        for owner in ("one", "two"):
            url = f"https://github.com/{owner}/openstick-installer/releases/download/v1/{self.zip.name}"
            with patch.object(releases, "download_with_progress", download), contextlib.redirect_stdout(io.StringIO()):
                ok, folder = releases.download_and_extract_asset(
                    {"name": self.zip.name, "browser_download_url": url}, "v1", self.root)
            self.assertTrue(ok)
            self.assertEqual((folder / "full_emmc.bin").read_text(), url)


if __name__ == "__main__":
    unittest.main()
