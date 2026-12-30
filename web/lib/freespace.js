// What a fast flash of a full backup may leave out: space that an ext4 file system's own map says is free.
// The same rules as openstick/fast_flash.py, which tests/test_web_setup.py compares it with. When in any
// doubt about a file system, nothing in it is left out.
import { MIB } from "./usb.js";

const SECTOR = 512;
const SKIP_IN = ["system", "cache", "userdata", "rootfs"]; // only these: persist, for example, holds calibration
const KNOWN = 0x2 | 0x40 | 0x80 | 0x200 | 0x2000 | 0x8000;

function hasSuperBackup(group, sparse) {
  if (group <= 1 || !sparse) return true;
  return [3, 5, 7].some((base) => {
    let power = base;
    while (power < group) power *= base;
    return power === group;
  });
}

/** {size, blocks, free: one byte for each block, 1 = free}, or null if in any doubt. */
export async function freeBlocks(blob, offset, maxBytes) {
  const read = async (at, count) => new DataView(await blob.slice(offset + at, offset + at + count).arrayBuffer());
  const sb = await read(1024, 1024);
  if (sb.byteLength < 1024 || sb.getUint16(56, true) !== 0xef53) return null;
  const u32 = (at) => sb.getUint32(at, true);
  const [compat, incompat, roCompat] = [u32(92), u32(96), u32(100)];
  if (u32(76) < 1 || !(sb.getUint16(58, true) & 1)) return null;
  // An unfinished journal makes the map out of date; other unknown features change the layout
  if (incompat & ~KNOWN || roCompat & 0x200 || compat & 0x200) return null;

  const wide = Boolean(incompat & 0x80);
  if (u32(24) > 6) return null;
  const size = 1024 << u32(24);
  const blocks = u32(4) + (wide ? u32(336) * 2 ** 32 : 0);
  const expected = u32(12) + (wide ? u32(344) * 2 ** 32 : 0);
  const [first, perGroup, inodesPerGroup] = [u32(20), u32(32), u32(40)];
  const descSize = wide ? sb.getUint16(254, true) : 32;
  if (blocks <= first || perGroup <= 0 || perGroup > size * 8 || descSize < 32 || blocks * size > maxBytes) return null;

  const groups = Math.ceil((blocks - first) / perGroup);
  const table = await read((first + 1) * size, groups * descSize);
  if (table.byteLength < groups * descSize) return null;
  const gdtBlocks = Math.ceil((groups * descSize) / size) + sb.getUint16(206, true);
  const inodeBlocks = Math.ceil((inodesPerGroup * sb.getUint16(88, true)) / size);

  const free = new Uint8Array(blocks);
  const metadata = [[0, first + 1]];
  for (let group = 0; group < groups; group++) {
    const at = group * descSize;
    const place = (n) => table.getUint32(at + n * 4, true) + (wide && descSize >= 64 ? table.getUint32(at + 32 + n * 4, true) * 2 ** 32 : 0);
    const start = first + group * perGroup;
    const count = Math.min(perGroup, blocks - start);
    metadata.push([place(0), 1], [place(1), 1], [place(2), inodeBlocks]);
    if (hasSuperBackup(group, Boolean(roCompat & 1))) metadata.push([start, 1 + gdtBlocks]);
    if (roCompat & 0x410 && table.getUint16(at + 18, true) & 2) {
      free.fill(1, start, start + count); // never used, so its map was never written
      continue;
    }
    if (place(0) >= blocks) return null;
    const bits = await read(place(0) * size, size);
    if (bits.byteLength < size) return null;
    for (let i = 0; i < count; i++) free[start + i] = (bits.getUint8(i >> 3) >> (i & 7)) & 1 ? 0 : 1;
  }
  for (const [start, count] of metadata) {
    if (start + count > blocks) return null;
    free.fill(0, start, start + count);
  }
  // The file system keeps its own total. Any difference means this reading of it is wrong.
  return free.reduce((sum, one) => sum + one, 0) === expected ? { size, blocks, free } : null;
}

/** [first sector, count] of the free space in a full backup. Whether it is all zeros is still to be checked. */
export async function freeSpace(blob, parts) {
  const found = [];
  const add = (from, to) => {
    if (to > from) found.push([from / SECTOR, (to - from) / SECTOR]);
  };
  for (const name of SKIP_IN) {
    const part = parts.get(name);
    if (!part) continue;
    const offset = part.start * SECTOR;
    const length = Math.min(part.count * SECTOR, blob.size - offset);
    const layout = await freeBlocks(blob, offset, length);
    if (!layout) continue;
    const { size, blocks, free } = layout;
    for (let start = free.indexOf(1); start >= 0;) {
      let end = free.indexOf(0, start);
      if (end < 0) end = blocks;
      add(offset + start * size, offset + end * size);
      start = free.indexOf(1, end);
    }
    // Beyond the file system. Some systems keep a note at the very end of a partition.
    add(offset + blocks * size, offset + length - MIB);
  }
  return found;
}
