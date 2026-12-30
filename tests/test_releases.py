"""Tests for GitHub Releases querying and asset downloading."""

import contextlib
import io
import json
import shutil
import ssl
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch, MagicMock

from openstick.releases import (
    find_matching_asset,
    calculate_sha256,
    find_raw_image_in_dir,
    download_and_extract_asset,
    extract_local_release_zip,
)
from openstick import releases
from openstick.edl import create_synthetic_raw_image


def release(tag, *names, **extra):
    return {"tag_name": tag, "assets": [{"name": n, "browser_download_url": "mock://"} for n in names], **extra}


@contextlib.contextmanager
def github(by_repo):
    """Fake the releases API. A repo not listed answers HTTP 404."""
    def urlopen(req, timeout=None, context=None):
        for repo, data in by_repo.items():
            if f"/repos/{repo}/releases" in req.full_url:
                return io.BytesIO(json.dumps(data).encode())
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", None, None)

    with patch("urllib.request.urlopen", urlopen), contextlib.redirect_stdout(io.StringIO()), \
            contextlib.redirect_stderr(io.StringIO()):
        yield


class TestImageSearch(unittest.TestCase):
    def found(self, board, by_repo):
        with github(by_repo):
            result = releases.find_release_image(board)
        return result and (result[0], result[1]["tag_name"])

    def test_fork_preferred(self):
        image = "openstick-ufi003-linux.zip"
        self.assertEqual(self.found("ufi003", {
            releases.FORK_REPO: [release("ufi003-image-2", image, prerelease=True)],
            releases.UPSTREAM_REPO: [release("v9", image)],
        }), (releases.FORK_REPO, "ufi003-image-2"))

    def test_falls_back_to_upstream(self):
        self.assertEqual(self.found("hmuf02", {
            releases.FORK_REPO: [release("ufi003-image-2", "openstick-ufi003-linux.zip")],
            releases.UPSTREAM_REPO: [release("v0.0.7", "openstick-hmuf02-linux.zip")],
        }), (releases.UPSTREAM_REPO, "v0.0.7"))

    def test_older_release_is_searched_and_drafts_are_not(self):
        image = "openstick-ufi003-linux.zip"
        self.assertEqual(self.found("ufi003", {releases.FORK_REPO: [
            release("draft", image, draft=True),
            release("v1.0.0", "openstick-installer.zip"),
            release("ufi003-image-1", image),
        ]}), (releases.FORK_REPO, "ufi003-image-1"))

    def test_bad_uz801_tags_are_skipped(self):
        image = "openstick-uz801-linux.zip"
        bad = [release(f"v0.0.{n}", image) for n in range(5, 0, -1)]
        self.assertIsNone(self.found("uz801", {releases.UPSTREAM_REPO: bad}))
        self.assertIsNone(self.found("uz801-v3", {releases.UPSTREAM_REPO: bad}))
        self.assertEqual(self.found("uz801", {releases.UPSTREAM_REPO: bad + [release("v0.0.6", image)]}),
                         (releases.UPSTREAM_REPO, "v0.0.6"))

    def test_unreachable_fork_falls_back(self):
        self.assertEqual(self.found("hmuf02", {
            releases.UPSTREAM_REPO: [release("v0.0.7", "openstick-hmuf02-linux.zip")],
        }), (releases.UPSTREAM_REPO, "v0.0.7"))

    def test_neither_has_an_image(self):
        self.assertIsNone(self.found("jz08v51", {releases.FORK_REPO: [], releases.UPSTREAM_REPO: []}))


class TestCertificateFailure(unittest.TestCase):
    """Without a verified certificate, only a download with a digest to check may go ahead."""

    def setUp(self):
        self.test_dir = Path(tempfile.mkdtemp())
        self.unverified = []

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def urlopen(self, req, timeout=None, context=None):
        if context is None:
            raise urllib.error.URLError("[SSL: CERTIFICATE_VERIFY_FAILED]")
        self.assertEqual(context.verify_mode, ssl.CERT_NONE)
        self.unverified.append(req.full_url)
        response = io.BytesIO(b"not the expected file")
        response.headers = {}
        return response

    def download(self, **asset):
        asset = {"name": "openstick-ufi003-linux.zip", "browser_download_url": "https://example.invalid/a", **asset}
        with patch("urllib.request.urlopen", self.urlopen), \
                patch.object(releases, "_SYSTEM_CA_BUNDLE", str(self.test_dir / "none")), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return download_and_extract_asset(asset, "tag", self.test_dir)

    def test_no_digest_is_refused(self):
        self.assertEqual(self.download(), (False, None))
        self.assertEqual(self.unverified, [])

    def test_wrong_digest_is_refused(self):
        self.assertEqual(self.download(digest="sha256:" + "0" * 64), (False, None))
        self.assertEqual(len(self.unverified), 1)
        self.assertEqual(list(self.test_dir.rglob("*.zip")), [])

    def test_release_list_is_never_read_unverified(self):
        with patch("urllib.request.urlopen", self.urlopen), \
                patch.object(releases, "_SYSTEM_CA_BUNDLE", str(self.test_dir / "none")), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertIsNone(releases.get_latest_release())
        self.assertEqual(self.unverified, [])


class TestReleases(unittest.TestCase):
    def setUp(self):
        self.test_dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_find_matching_asset_linux(self):
        release = {
            "assets": [
                {"name": "openstick-installer.zip", "browser_download_url": "https://..."},
                {"name": "openstick-uz801-linux.zip", "browser_download_url": "https://..."},
                {"name": "openstick-hmuf02-linux.zip", "browser_download_url": "https://..."},
                {"name": "openstick-hmmifib-linux.zip", "browser_download_url": "https://..."},
                {"name": "openstick-jz08v51-linux.zip", "browser_download_url": "https://..."},
                {"name": "openstick-uz801-stock-recovery.zip", "browser_download_url": "https://..."},
            ]
        }
        uz_asset = find_matching_asset(release, "uz801", mode="linux")
        self.assertIsNotNone(uz_asset)
        self.assertEqual(uz_asset["name"], "openstick-uz801-linux.zip")

        hmuf_asset = find_matching_asset(release, "hmuf02", mode="linux")
        self.assertIsNotNone(hmuf_asset)
        self.assertEqual(hmuf_asset["name"], "openstick-hmuf02-linux.zip")

        mifib_asset = find_matching_asset(release, "hmmifib", mode="linux")
        self.assertIsNotNone(mifib_asset)
        self.assertEqual(mifib_asset["name"], "openstick-hmmifib-linux.zip")

        mifib_alias_asset = find_matching_asset(
            {"assets": [{"name": "openstick-hm-mifib-linux.zip", "browser_download_url": "https://..."}]},
            "hmmifib",
            mode="linux",
        )
        self.assertIsNotNone(mifib_alias_asset)
        self.assertEqual(mifib_alias_asset["name"], "openstick-hm-mifib-linux.zip")

        jz_asset = find_matching_asset(release, "jz08v51", mode="linux")
        self.assertIsNotNone(jz_asset)
        self.assertEqual(jz_asset["name"], "openstick-jz08v51-linux.zip")

    def test_find_matching_asset_does_not_cross_match_other_board_or_installer(self):
        release = {
            "assets": [
                {"name": "openstick-installer.zip", "browser_download_url": "https://..."},
                {"name": "openstick-uz801-linux.zip", "browser_download_url": "https://..."},
            ]
        }
        self.assertIsNone(find_matching_asset(release, "hmuf02", mode="linux"))

    def test_extract_local_release_zip(self):
        import zipfile
        raw_src = self.test_dir / "src_emmc.bin"
        create_synthetic_raw_image(raw_src)
        local_zip = self.test_dir / "openstick-hmuf02-linux.zip"
        with zipfile.ZipFile(local_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.write(raw_src, arcname="full_emmc.bin")

        ok, extracted = extract_local_release_zip(local_zip, self.test_dir)
        self.assertTrue(ok)
        self.assertIsNotNone(extracted)
        self.assertTrue((extracted / "full_emmc.bin").is_file())

    def test_find_matching_asset_stock(self):
        release = {
            "assets": [
                {"name": "openstick-uz801-linux.zip", "browser_download_url": "https://..."},
                {"name": "openstick-uz801-stock-recovery.zip", "browser_download_url": "https://..."},
            ]
        }
        asset = find_matching_asset(release, "uz801", mode="stock")
        self.assertIsNotNone(asset)
        self.assertEqual(asset["name"], "openstick-uz801-stock-recovery.zip")

    def test_calculate_sha256(self):
        test_file = self.test_dir / "sample.bin"
        test_file.write_bytes(b"OpenStick Installer Test Content")
        digest = calculate_sha256(test_file)
        self.assertIsInstance(digest, str)
        self.assertEqual(len(digest), 64)

    def test_find_raw_image_in_dir(self):
        # Empty dir
        self.assertIsNone(find_raw_image_in_dir(self.test_dir))

        # Dir with raw image containing EFI PART
        raw_img = self.test_dir / "custom_image.bin"
        create_synthetic_raw_image(raw_img)

        found = find_raw_image_in_dir(self.test_dir)
        self.assertIsNotNone(found)
        self.assertEqual(found, raw_img)

    def test_download_and_extract_asset_dry_run(self):
        asset = {"name": "openstick-uz801-linux.zip", "size": 1024}
        ok, extracted = download_and_extract_asset(
            asset=asset,
            tag_name="v0.1.0",
            project_root=self.test_dir,
            mode="linux",
            dry_run=True,
        )
        self.assertTrue(ok)
        self.assertIsNotNone(extracted)
        self.assertTrue((extracted / "full_emmc.bin").exists())


if __name__ == "__main__":
    unittest.main()
