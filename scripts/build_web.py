#!/usr/bin/env python3
"""Put the web flasher together in dist/web: the page, the loader, the photos and, with --image, the image.

Browsers may not download files from GitHub Releases, so the page serves the image itself, in parts
that are small enough for GitHub Pages (100 MB). To try the page on this computer:

    python scripts/build_web.py --image dist/openstick-ufi003-linux.zip
    python -m http.server 8000 --bind 127.0.0.1 --directory dist/web
"""

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from openstick.edl import parse_gpt_from_raw_image  # noqa: E402
from openstick.fast_flash import regions_to_write  # noqa: E402

PHOTOS = ("ufi003-closed.jpg", "ufi003-board-button-side.jpg", "desktop.png", "desktop-menu.png", "desktop-apps.png")
PART_SIZE = 90_000_000


def empty_space(image: Path) -> list:
    """[first sector, count] of what a fast flash leaves out, worked out as the installer does."""
    with tempfile.TemporaryDirectory(dir=image.parent) as tmp:
        with zipfile.ZipFile(image) as z:
            raw = Path(z.extract("full_emmc.bin", tmp))
        with open(raw, "rb") as f:
            f.seek(2048 * 512)
            if not f.read(32).startswith(b"OPENSTICK-SETUP-READY-2"):
                raise ValueError(f"{image} cannot set itself up with everything on the page. Build a new image first")
        regions, _ = regions_to_write(raw, parse_gpt_from_raw_image(raw))
    ends = [(start + count) for start, count in regions]
    return [[end, start - end] for end, (start, _) in zip(ends, regions[1:])]


def split_image(image: Path, folder: Path, part_size: int = PART_SIZE) -> dict:
    """Copy image into folder in parts and describe them in manifest.json."""
    folder.mkdir(parents=True)
    parts = []
    with open(image, "rb") as f:
        while data := f.read(part_size):
            name = f"part{len(parts):02d}.bin"
            (folder / name).write_bytes(data)
            parts.append({"file": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    if not parts:
        raise ValueError(f"{image} is empty")
    manifest = {"name": image.name, "size": sum(p["size"] for p in parts), "parts": parts}
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    return manifest


def build(out: Path, image: Path = None) -> None:
    empty = empty_space(image) if image else []
    if out.exists():
        if not (out / "index.html").is_file():
            raise ValueError(f"{out} exists and is not a built page")
        shutil.rmtree(out)
    shutil.copytree(ROOT / "web", out, ignore=shutil.ignore_patterns("package.json", "README.md"))
    shutil.copy(ROOT / "loaders" / "prog_emmc_firehose_8916.mbn", out / "loader.mbn")
    (out / "images").mkdir()
    for photo in PHOTOS:
        shutil.copy(ROOT / "docs" / "images" / photo, out / "images")
    if image:
        manifest = split_image(image, out / "image")
        manifest["empty"] = empty
        (out / "image" / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=ROOT / "dist" / "web")
    parser.add_argument("--image", type=Path, help="openstick-ufi003-linux.zip to serve with the page")
    args = parser.parse_args()
    try:
        build(args.out, args.image)
    except (OSError, ValueError) as e:
        print(f"[-] {e}", file=sys.stderr)
        return 1
    print(f"[+] {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
