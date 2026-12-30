"""Work out which parts of a raw eMMC image a fast flash has to write.

Most of an image is empty space inside large ext4 file systems. A part is left out only if the file
system's own map says it is free and it is also all zeros in the image. Everything else is written
in full: partition tables, boot chain, modem, calibration, and any file system that is not clearly
understood. What is left out keeps its old content on the stick, so old data can still be recovered
from it. A full flash overwrites that too.
"""

import struct
from pathlib import Path
from typing import BinaryIO, Dict, List, Optional, Tuple

SECTOR_SIZE = 512
WINDOW = 1024 * 1024
# Only these: persist, for example, holds calibration
SKIP_IN = ("system", "cache", "userdata", "rootfs")

_CLEAN = 0x1
_COMPAT_SPARSE_SUPER2 = 0x200
_INCOMPAT_KNOWN = 0x2 | 0x40 | 0x80 | 0x200 | 0x2000 | 0x8000  # filetype, extents, 64bit, flex_bg, csum_seed, inline
_INCOMPAT_64BIT = 0x80
_RO_SPARSE_SUPER, _RO_GDT_CSUM, _RO_BIGALLOC, _RO_METADATA_CSUM = 0x1, 0x10, 0x200, 0x400
_BG_BLOCK_UNINIT = 0x2


def _has_super_backup(group: int, sparse: bool) -> bool:
    if group <= 1 or not sparse:
        return True
    for base in (3, 5, 7):
        power = base
        while power < group:
            power *= base
        if power == group:
            return True
    return False


def ext4_free_blocks(f: BinaryIO, offset: int, max_bytes: int) -> Optional[Tuple[int, int, bytearray]]:
    """(block size, block count, one byte for each block: 1 = free), or None if in any doubt."""
    f.seek(offset + 1024)
    sb = f.read(1024)
    if len(sb) < 1024 or struct.unpack_from("<H", sb, 56)[0] != 0xEF53:
        return None

    def u32(pos: int) -> int:
        return struct.unpack_from("<I", sb, pos)[0]

    compat, incompat, ro_compat = u32(92), u32(96), u32(100)
    if u32(76) < 1 or not struct.unpack_from("<H", sb, 58)[0] & _CLEAN:
        return None
    # An unfinished journal (0x4) makes the map out of date; other unknown features change the layout
    if incompat & ~_INCOMPAT_KNOWN or ro_compat & _RO_BIGALLOC or compat & _COMPAT_SPARSE_SUPER2:
        return None

    wide = bool(incompat & _INCOMPAT_64BIT)
    if u32(24) > 6:
        return None
    size = 1024 << u32(24)
    blocks = u32(4) | (u32(336) << 32 if wide else 0)
    free_expected = u32(12) | (u32(344) << 32 if wide else 0)
    first, per_group, inodes_per_group = u32(20), u32(32), u32(40)
    inode_size = struct.unpack_from("<H", sb, 88)[0]
    desc_size = struct.unpack_from("<H", sb, 254)[0] if wide else 32
    if not blocks > first or not 0 < per_group <= size * 8 or desc_size < 32 or blocks * size > max_bytes:
        return None

    groups = -(-(blocks - first) // per_group)
    f.seek(offset + (first + 1) * size)
    table = f.read(groups * desc_size)
    if len(table) < groups * desc_size:
        return None
    gdt_blocks = -(-groups * desc_size // size) + struct.unpack_from("<H", sb, 206)[0]
    itable_blocks = -(-inodes_per_group * inode_size // size)
    has_flags = bool(ro_compat & (_RO_GDT_CSUM | _RO_METADATA_CSUM))

    free = bytearray(blocks)
    metadata: List[Tuple[int, int]] = [(0, first + 1)]
    for group in range(groups):
        desc = table[group * desc_size : (group + 1) * desc_size]
        places = list(struct.unpack_from("<III", desc, 0))
        if wide and desc_size >= 64:
            places = [low | high << 32 for low, high in zip(places, struct.unpack_from("<III", desc, 32))]
        start = first + group * per_group
        count = min(per_group, blocks - start)
        metadata += [(places[0], 1), (places[1], 1), (places[2], itable_blocks)]
        if _has_super_backup(group, bool(ro_compat & _RO_SPARSE_SUPER)):
            metadata.append((start, 1 + gdt_blocks))
        if has_flags and struct.unpack_from("<H", desc, 18)[0] & _BG_BLOCK_UNINIT:
            # Never used, so its map was never written: free apart from the metadata
            free[start : start + count] = b"\x01" * count
            continue
        if places[0] >= blocks:
            return None
        f.seek(offset + places[0] * size)
        bits = int.from_bytes(f.read(size), "little")
        text = format(bits, f"0{size * 8}b")[::-1][:count]
        free[start : start + count] = text.encode().translate(_BIT_TO_FREE)
    for start, count in metadata:
        if start + count > blocks:
            return None
        free[start : start + count] = bytes(count)
    # The file system keeps its own total. Any difference means this reading of it is wrong.
    return (size, blocks, free) if sum(free) == free_expected else None


_BIT_TO_FREE = bytes.maketrans(b"01", b"\x01\x00")


def _empty_windows(f: BinaryIO, start: int, end: int) -> List[Tuple[int, int]]:
    """The all-zero stretches of start..end, looked at in whole windows."""
    found: List[Tuple[int, int]] = []
    zeros = bytes(WINDOW)
    position = -(-start // WINDOW) * WINDOW
    while position + WINDOW <= end:
        f.seek(position)
        if f.read(WINDOW) == zeros:
            if found and found[-1][1] == position:
                found[-1] = (found[-1][0], position + WINDOW)
            else:
                found.append((position, position + WINDOW))
        position += WINDOW
    return found


def regions_to_write(image: Path, gpt: Dict[str, Dict]) -> Tuple[List[Tuple[int, int]], List[str]]:
    """((first sector, sector count) of every part to write, names of partitions with parts left out)."""
    total = image.stat().st_size
    skip: List[Tuple[int, int]] = []
    names = []
    with open(image, "rb") as f:
        for name in SKIP_IN:
            part = gpt.get(name)
            if not part:
                continue
            offset, length = part["byte_offset"], min(part["byte_size"], total - part["byte_offset"])
            layout = ext4_free_blocks(f, offset, length)
            if not layout:
                continue
            size, blocks, free = layout
            before = len(skip)
            start = free.find(1)
            while start >= 0:
                end = free.find(0, start)
                end = blocks if end < 0 else end
                skip += _empty_windows(f, offset + start * size, offset + end * size)
                start = free.find(1, end)
            # Beyond the file system. Some systems keep a note at the very end of a partition.
            skip += _empty_windows(f, offset + blocks * size, offset + length - WINDOW)
            if len(skip) > before:
                names.append(name)
    regions = []
    position = 0
    for start, end in sorted(skip):
        if start > position:
            regions.append((position // SECTOR_SIZE, (start - position) // SECTOR_SIZE))
        position = end
    if position < total:
        regions.append((position // SECTOR_SIZE, -(-(total - position) // SECTOR_SIZE)))
    return regions, names
