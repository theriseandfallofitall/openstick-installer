"""GitHub Releases management and universal raw image downloading for OpenStick."""

import hashlib
import json
import os
import shutil
import ssl
import sys
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from openstick import style

FORK_REPO = "theriseandfallofitall/openstick-installer"
UPSTREAM_REPO = "Basistiy/openstick-installer"
IMAGE_REPOS = (FORK_REPO, UPSTREAM_REPO)  # searched in this order
DEFAULT_GITHUB_REPO = FORK_REPO

# Upstream's UZ801 images in these releases are corrupt or oversized
BAD_UZ801_TAGS = ("v0.0.1", "v0.0.2", "v0.0.3", "v0.0.4", "v0.0.5")

_SYSTEM_CA_BUNDLE = "/etc/ssl/cert.pem"  # present on macOS, where Python may not use it


def _urlopen_with_cert_fallback(req: urllib.request.Request, timeout: int = 30, allow_unverified: bool = False):
    """
    Open URL with standard SSL verification first.
    If local certificate verification fails (common on bare macOS Python installations),
    retry with the system's certificate bundle. Only with allow_unverified, for a download
    that is then checked against a SHA-256 digest, fall back to an unverified connection.
    """
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.URLError as e:
        if "CERTIFICATE_VERIFY_FAILED" not in str(e):
            raise
        if os.path.isfile(_SYSTEM_CA_BUNDLE):
            try:
                ctx = ssl.create_default_context(cafile=_SYSTEM_CA_BUNDLE)
                return urllib.request.urlopen(req, timeout=timeout, context=ctx)
            except (urllib.error.URLError, ssl.SSLError):
                pass
        if not allow_unverified:
            raise
        return urllib.request.urlopen(req, timeout=timeout, context=ssl._create_unverified_context())


def get_latest_release(
    repo: str = DEFAULT_GITHUB_REPO,
    device_id: Optional[str] = None,
    mode: str = "linux",
) -> Optional[Dict]:
    """
    Fetch the newest published (non-draft, pre-releases included) release from GitHub API.
    With device_id, the newest release that has an image for that board.
    Returns the release dict or None on failure.
    """
    url = f"https://api.github.com/repos/{repo}/releases?per_page=100"
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; OpenStickInstaller/1.0)",
        "Accept": "application/vnd.github.v3+json",
    }
    req = urllib.request.Request(url, headers=headers)

    try:
        # Never unverified: the download digests come from this answer
        with _urlopen_with_cert_fallback(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, list):
                for r in data:
                    if r.get("draft", False):
                        continue
                    if device_id is None or find_matching_asset(r, device_id, mode=mode):
                        return r
    except Exception as e:
        print(f"[-] Failed to fetch releases from GitHub ({repo}): {e}", file=sys.stderr)
        if "CERTIFICATE_VERIFY_FAILED" in str(e):
            print("    Python could not check GitHub's certificate. On macOS, run", file=sys.stderr)
            print("    'Install Certificates.command' from the Python folder in Applications.", file=sys.stderr)

    return None


def find_release_image(device_id: str, mode: str = "linux") -> Optional[Tuple[str, Dict, Dict]]:
    """
    Search IMAGE_REPOS in order for an image for this board.
    Returns (repo, release, asset), or None if neither repo offers one.
    """
    for repo in IMAGE_REPOS:
        print(f"[*] Looking for an image in the releases of github.com/{repo}...")
        release = get_latest_release(repo, device_id, mode)
        asset = find_matching_asset(release, device_id, mode=mode) if release else None
        if asset:
            return repo, release, asset
    return None


def find_matching_asset(release: Dict, device_id: str, mode: str = "linux") -> Optional[Dict]:
    """
    Find matching asset file in the release for the selected device model.
    Looks for assets like:
      - openstick-uz801-linux.zip / openstick-hmuf02-linux.zip / openstick-hmmifib-linux.zip / openstick-jz08v51-linux.zip
      - openstick-uz801-debian.zip / openstick-hmuf02-debian.zip / openstick-hmmifib-debian.zip / openstick-jz08v51-debian.zip
      - uz801-linux.zip / hmuf02-linux.zip / hmmifib-linux.zip / jz08v51-linux.zip
    Never falls back to openstick-installer.zip or an asset for a different board,
    and never offers a UZ801 image from BAD_UZ801_TAGS.
    """
    device_id = device_id.lower().strip()
    if not device_id:
        return None
    assets = release.get("assets", [])

    # Build candidate tokens for this board (canonical ID + any longer/hyphenated aliases)
    from openstick.devices import DEVICE_ALIASES, get_device_by_id
    dev = get_device_by_id(device_id)
    canonical_id = dev.id if dev else device_id
    if canonical_id == "uz801" and mode != "stock" and release.get("tag_name") in BAD_UZ801_TAGS:
        return None
    tokens = [canonical_id]
    if device_id not in tokens:
        tokens.append(device_id)
    for alias, target in DEVICE_ALIASES.items():
        if target == canonical_id and alias not in tokens and len(alias) >= 4:
            tokens.append(alias)

    # 1. Exact board + mode match
    for asset in assets:
        name = asset.get("name", "").lower()
        if not name.endswith(".zip") or "installer" in name:
            continue

        if any(tok in name for tok in tokens):
            if mode in ("linux", "debian") and ("linux" in name or "debian" in name):
                return asset
            elif mode == "stock" and ("stock" in name or "recovery" in name):
                return asset

    # 2. Same-board fallback (e.g. openstick-hmuf02.zip without explicit 'linux' suffix)
    if mode in ("linux", "debian"):
        for asset in assets:
            name = asset.get("name", "").lower()
            if (
                name.endswith(".zip")
                and "installer" not in name
                and "stock" not in name
                and "recovery" not in name
                and any(tok in name for tok in tokens)
            ):
                return asset

    return None


def calculate_sha256(file_path: Path) -> str:
    """Calculate the SHA-256 hexadecimal digest of a local file."""
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def download_with_progress(
    url: str,
    output_path: Path,
    expected_size: Optional[int] = None,
    allow_unverified: bool = True,
) -> bool:
    """
    Download a file via HTTP streaming with a clean progress indicator.
    Pass allow_unverified=False unless the file is then checked against a SHA-256 digest.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = output_path.with_suffix(output_path.suffix + ".part")

    headers = {"User-Agent": "Mozilla/5.0 (compatible; OpenStickInstaller/1.0)"}
    req = urllib.request.Request(url, headers=headers)

    try:
        with _urlopen_with_cert_fallback(req, timeout=30, allow_unverified=allow_unverified) as resp:
            total_size = expected_size or int(resp.headers.get("Content-Length", 0))
            downloaded = 0
            block_size = 65536
            live = style.LiveLine()

            with open(temp_path, "wb") as f:
                while True:
                    chunk = resp.read(block_size)
                    if not chunk:
                        break
                    f.write(chunk)
                    downloaded += len(chunk)

                    mb_done = downloaded / (1024 * 1024)
                    if total_size > 0:
                        percent = (downloaded / total_size) * 100
                        amount = f"{mb_done:.1f} MB / {total_size / (1024 * 1024):.1f} MB ({percent:.1f}%)"
                        live.show(
                            f"[*] Downloading: {style.bar(percent)} {amount}",
                            f"[*] Downloading: {style.bar(percent, 10)} {amount}",
                            f"[*] Downloading: {amount}",
                            f"{percent:.1f}%",
                        )
                    else:
                        live.show(f"[*] Downloading: {mb_done:.1f} MB", f"{mb_done:.1f} MB")

            print()  # newline
            if temp_path.exists():
                if output_path.exists():
                    output_path.unlink()
                shutil.move(str(temp_path), str(output_path))
            return True

    except Exception as e:
        print(f"\n[-] Download error: {e}", file=sys.stderr)
        if temp_path.exists():
            temp_path.unlink()
        return False


def find_raw_image_in_dir(extracted_dir: Path) -> Optional[Path]:
    """
    Locate full raw eMMC image inside an extracted directory.
    Checks for full_emmc.bin or any .bin/.img file containing 'EFI PART' at offset 512.
    """
    if not extracted_dir.exists():
        return None

    # Check for direct full_emmc.bin
    candidate = extracted_dir / "full_emmc.bin"
    if candidate.exists() and candidate.stat().st_size > 0:
        return candidate

    # Search all .bin and .img files
    for file in extracted_dir.glob("*"):
        if file.is_file() and file.suffix.lower() in (".bin", ".img"):
            try:
                if file.stat().st_size >= 1024:
                    with open(file, "rb") as f:
                        f.seek(512)
                        sig = f.read(8)
                        if sig == b"EFI PART":
                            return file
            except Exception:
                pass

    return None


def download_and_extract_asset(
    asset: Dict,
    tag_name: str,
    project_root: Path,
    mode: str = "linux",
    dry_run: bool = False,
) -> Tuple[bool, Optional[Path]]:
    """
    Download a release zip asset into .cache/releases/<owner>-<tag>/, verify its checksum,
    and extract into a folder. Returns (success, extracted_path).
    """
    asset_name = asset["name"]
    # The fork and upstream can use the same tag and file name for different images
    owner = asset.get("browser_download_url", "").partition("https://github.com/")[2].partition("/")[0]
    cache_dir = project_root / ".cache" / "releases" / (f"{owner}-{tag_name}" if owner else tag_name)
    zip_path = cache_dir / asset_name
    extract_dir = cache_dir / Path(asset_name).stem

    if dry_run:
        print(f"[DRY-RUN] Simulating download and extraction of {asset_name}...")
        extract_dir.mkdir(parents=True, exist_ok=True)
        # Create a synthetic full_emmc.bin for dry-run
        from openstick.edl import create_synthetic_raw_image
        raw_img = extract_dir / "full_emmc.bin"
        if not raw_img.exists():
            create_synthetic_raw_image(raw_img)
        return True, extract_dir

    # 1. Check if already extracted
    if extract_dir.exists() and any(extract_dir.iterdir()):
        print(f"[+] Found cached image files in: {extract_dir.relative_to(project_root)}")
        return True, extract_dir

    # 2. Check if zip is already downloaded and valid
    expected_digest = asset.get("digest", "")
    expected_sha256 = expected_digest.split("sha256:", 1)[1] if expected_digest.startswith("sha256:") else None

    need_download = True
    if zip_path.exists():
        if expected_sha256:
            actual_sha = calculate_sha256(zip_path)
            if actual_sha == expected_sha256:
                print(f"[+] Using cached download: {zip_path.name} (SHA-256 verified)")
                need_download = False
            else:
                print(f"[!] Cached file checksum mismatch, re-downloading...")
        else:
            need_download = False

    # 3. Download if needed
    if need_download:
        download_url = asset["browser_download_url"]
        print(f"[*] Downloading {asset_name} from GitHub Release '{tag_name}'...")
        success = download_with_progress(
            download_url,
            zip_path,
            expected_size=asset.get("size"),
            allow_unverified=expected_sha256 is not None,
        )
        if not success:
            return False, None

        if expected_sha256:
            actual_sha = calculate_sha256(zip_path)
            if actual_sha != expected_sha256:
                print("[-] Download verification failed: SHA-256 mismatch!", file=sys.stderr)
                zip_path.unlink()
                return False, None
            print("[+] SHA-256 checksum verified successfully.")

    # 4. Extract
    print(f"[*] Extracting {asset_name}...")
    try:
        extract_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(str(zip_path), "r") as z:
            extract_with_progress(z, str(extract_dir))

        # Remove macOS and documentation metadata files
        for f in extract_dir.iterdir():
            if f.is_file() and (f.suffix.lower() in [".txt", ".md", ".json", ".zip", ".log"] or f.name.startswith(".")):
                try:
                    f.unlink()
                except OSError:
                    pass

        print(f"[+] Extracted firmware files to: {extract_dir.relative_to(project_root)}")
        return True, extract_dir
    except Exception as e:
        print(f"[-] Failed to extract zip: {e}", file=sys.stderr)
        return False, None


def extract_with_progress(archive: zipfile.ZipFile, dest) -> None:
    """
    Unpack into dest with a progress line, as images are several GB. dest only appears once
    everything is unpacked, so an interrupted run can never leave part of an image to be flashed.
    """
    final = Path(dest).resolve()
    root = final.with_name(final.name + ".part")
    shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True)
    total = sum(info.file_size for info in archive.infolist()) or 1
    done, shown = 0, -1
    live = style.LiveLine()
    for info in archive.infolist():
        target = (root / info.filename).resolve()
        if target != root and root not in target.parents:
            raise ValueError(f"Unsafe path in archive: {info.filename}")
        if info.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(info) as src, open(target, "wb") as dst:
            while chunk := src.read(1024 * 1024):
                dst.write(chunk)
                done += len(chunk)
                percent = done * 100 // total
                if percent != shown:
                    shown = percent
                    live.show(
                        f"    Unpacking {style.bar(percent, 25)} {percent:3d}%",
                        f"    Unpacking {style.bar(percent, 10)} {percent:3d}%",
                        f"    Unpacking {percent:3d}%",
                        f"{percent}%",
                    )
    print()
    if final.exists():
        shutil.rmtree(final)
    root.rename(final)


def extract_local_release_zip(
    zip_path: Path,
    project_root: Path,
) -> Tuple[bool, Optional[Path]]:
    """
    Extract a locally built release zip (e.g. dist/openstick-hmuf02-linux.zip)
    into .cache/releases/local/<stem>/ for offline or pre-release installation.
    """
    if not zip_path.is_file():
        return False, None

    extract_dir = project_root / ".cache" / "releases" / "local" / zip_path.stem
    if extract_dir.exists() and any(extract_dir.iterdir()):
        # Refresh extraction if local zip is newer than cached extracted folder
        try:
            cached_img = find_raw_image_in_dir(extract_dir)
            if cached_img and cached_img.stat().st_mtime >= zip_path.stat().st_mtime:
                print(f"[+] Found cached local image files in: {extract_dir.relative_to(project_root)}")
                return True, extract_dir
        except OSError:
            pass

    print(f"[*] Extracting local firmware package {zip_path.name}...")
    try:
        extract_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(str(zip_path), "r") as z:
            extract_with_progress(z, str(extract_dir))
        print(f"[+] Extracted local firmware files to: {extract_dir.relative_to(project_root)}")
        return True, extract_dir
    except Exception as e:
        print(f"[-] Failed to extract local zip {zip_path.name}: {e}", file=sys.stderr)
        return False, None


def extract_custom_image_archive(
    zip_path: Path,
    project_root: Path,
    dry_run: bool = False,
) -> Tuple[bool, Optional[Path]]:
    """
    Extract a custom release zip into .cache/releases/custom/<stem>/
    and return the path to the extracted folder.
    """
    if dry_run:
        extract_dir = project_root / ".cache" / "releases" / "custom" / zip_path.stem
        extract_dir.mkdir(parents=True, exist_ok=True)
        raw_img = extract_dir / "full_emmc.bin"
        if not raw_img.exists():
            from openstick.edl import create_synthetic_raw_image
            create_synthetic_raw_image(raw_img)
        return True, extract_dir

    if not zip_path.is_file():
        print(f"[-] Custom image archive not found: {zip_path}", file=sys.stderr)
        return False, None

    extract_dir = project_root / ".cache" / "releases" / "custom" / zip_path.stem
    if extract_dir.exists() and any(extract_dir.iterdir()):
        try:
            cached_img = find_raw_image_in_dir(extract_dir)
            if cached_img and cached_img.stat().st_mtime >= zip_path.stat().st_mtime:
                print(f"[+] Found cached extracted custom image in: {extract_dir.relative_to(project_root)}")
                return True, extract_dir
        except OSError:
            pass

    print(f"[*] Extracting custom image archive {zip_path.name}...")
    try:
        extract_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(str(zip_path), "r") as z:
            extract_with_progress(z, str(extract_dir))

        for f in extract_dir.iterdir():
            if f.is_file() and (f.suffix.lower() in [".txt", ".md", ".json", ".zip", ".log"] or f.name.startswith(".")):
                try:
                    f.unlink()
                except OSError:
                    pass

        print(f"[+] Extracted custom firmware files to: {extract_dir.relative_to(project_root)}")
        return True, extract_dir
    except Exception as e:
        print(f"[-] Failed to extract custom zip {zip_path.name}: {e}", file=sys.stderr)
        return False, None


def prepare_custom_raw_image(
    image_path: Path,
    project_root: Path,
    dry_run: bool = False,
) -> Tuple[bool, Optional[Path]]:
    """
    Prepare a custom raw eMMC image file for flashing.
    If image is a .zip archive, extracts it and locates full_emmc.bin inside.
    If image is a .bin/.img file, creates a working copy in .cache/custom/
    so the user's source file remains unmodified when calibration is injected in-place.
    """
    if dry_run:
        cache_dir = project_root / ".cache" / "custom"
        cache_dir.mkdir(parents=True, exist_ok=True)
        target = cache_dir / (image_path.name if image_path.name.endswith(".bin") else "full_emmc.bin")
        if not target.exists():
            from openstick.edl import create_synthetic_raw_image
            create_synthetic_raw_image(target)
        return True, target

    if not image_path.exists():
        print(f"[-] Custom image not found: {image_path}", file=sys.stderr)
        return False, None

    if image_path.is_file() and image_path.suffix.lower() == ".zip":
        ok, extract_dir = extract_custom_image_archive(image_path, project_root, dry_run=dry_run)
        if not ok or not extract_dir:
            return False, None
        raw_img = find_raw_image_in_dir(extract_dir)
        if not raw_img:
            print(f"[-] No raw eMMC image (.bin or full_emmc.bin) found inside {image_path.name}.", file=sys.stderr)
            return False, None
        return True, raw_img

    if image_path.is_dir():
        raw_img = find_raw_image_in_dir(image_path)
        if not raw_img:
            print(f"[-] No raw eMMC image found inside directory {image_path}.", file=sys.stderr)
            return False, None
        image_path = raw_img

    # Validate GPT signature if file size >= 1024 bytes
    try:
        if image_path.stat().st_size >= 1024:
            with open(image_path, "rb") as f:
                f.seek(512)
                sig = f.read(8)
                if sig != b"EFI PART":
                    print(f"[!] Warning: Image does not have standard GPT signature at sector 1 ('{sig.decode('ascii', errors='replace')}').")
    except OSError:
        pass

    # Create working copy in .cache/custom/ to protect original image from in-place modification
    cache_dir = project_root / ".cache" / "custom"
    cache_dir.mkdir(parents=True, exist_ok=True)
    working_copy = cache_dir / image_path.name

    try:
        if (
            working_copy.exists()
            and working_copy.stat().st_size == image_path.stat().st_size
            and working_copy.stat().st_mtime >= image_path.stat().st_mtime
        ):
            print(f"[+] Using cached working copy in {working_copy.relative_to(project_root)}")
            return True, working_copy

        print(f"[*] Preparing working copy of custom image in {working_copy.relative_to(project_root)}...")
        shutil.copyfile(image_path, working_copy)
        return True, working_copy
    except OSError as e:
        # Never fall back to the original: calibration is written into the image that gets flashed
        print(f"[-] Could not create a working copy in .cache: {e}", file=sys.stderr)
        return False, None
