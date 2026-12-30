// The partition table of a stick or an image. Not named gpt.js: ad blockers take that for an advert.
import { SECTOR } from "./firehose.js";

export const TABLE_SECTORS = 34; // MBR, header and 32 sectors of entries
const BACKUP_SECTORS = 33;

const CRC_TABLE = Uint32Array.from({ length: 256 }, (_, n) => {
  for (let bit = 0; bit < 8; bit++) n = n & 1 ? (n >>> 1) ^ 0xedb88320 : n >>> 1;
  return n;
});

export function crc32(bytes, before = 0) {
  let crc = ~before;
  for (let i = 0; i < bytes.length; i++) crc = CRC_TABLE[(crc ^ bytes[i]) & 0xff] ^ (crc >>> 8);
  return ~crc >>> 0;
}

const viewOf = (bytes) => new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
const headerCrc = (header) => {
  const copy = header.slice(0, 92);
  viewOf(copy).setUint32(16, 0, true);
  return crc32(copy);
};

/** {sectors, lastUsable, parts: Map(name -> {start, count})}, or null if there is no valid table. */
export function parseTable(bytes) {
  if (bytes.length < TABLE_SECTORS * SECTOR) return null;
  const header = bytes.subarray(SECTOR, 2 * SECTOR);
  if (new TextDecoder().decode(header.subarray(0, 8)) !== "EFI PART") return null;
  const view = viewOf(header);
  const entries = bytes.subarray(2 * SECTOR, TABLE_SECTORS * SECTOR);
  const [entryCount, entrySize] = [view.getUint32(80, true), view.getUint32(84, true)];
  if (view.getUint32(12, true) !== 92 || view.getBigUint64(72, true) !== 2n || entrySize !== 128 || entryCount > 128) return null;
  if (headerCrc(header) !== view.getUint32(16, true)) return null;
  if (crc32(entries.subarray(0, entryCount * entrySize)) !== view.getUint32(88, true)) return null;
  const parts = new Map();
  for (let at = 0; at < entryCount * entrySize; at += entrySize) {
    const entry = entries.subarray(at, at + entrySize);
    if (entry.subarray(0, 16).every((byte) => byte === 0)) continue;
    const start = Number(viewOf(entry).getBigUint64(32, true));
    const name = new TextDecoder("utf-16le").decode(entry.subarray(56)).split("\0")[0];
    parts.set(name, { start, count: Number(viewOf(entry).getBigUint64(40, true)) - start + 1 });
  }
  return { sectors: Number(view.getBigUint64(32, true)) + 1, lastUsable: Number(view.getBigUint64(48, true)), parts };
}

/** The image's table made to fit a stick: rootfs, the last partition, gets all the space that is left. */
export function fitTable(bytes, deviceSectors) {
  const table = parseTable(bytes);
  if (!table) throw new Error("The image has no valid partition table.");
  const [name, last] = [...table.parts].reduce((a, b) => (b[1].start > a[1].start ? b : a));
  const lastUsable = deviceSectors - BACKUP_SECTORS - 1;
  if (name !== "rootfs") throw new Error("This image cannot be resized: rootfs is not its last partition.");
  if (last.start + last.count - 1 > lastUsable) throw new Error("The image is too large for this stick.");

  const out = bytes.slice(0, TABLE_SECTORS * SECTOR);
  const entries = out.subarray(2 * SECTOR);
  for (let at = 0; at < entries.length; at += 128) {
    const entry = viewOf(entries.subarray(at, at + 128));
    if (Number(entry.getBigUint64(32, true)) === last.start) entry.setBigUint64(40, BigInt(lastUsable), true);
  }
  const makeHeader = (current, other, entriesAt) => {
    const header = out.slice(SECTOR, 2 * SECTOR);
    const view = viewOf(header);
    view.setBigUint64(24, BigInt(current), true);
    view.setBigUint64(32, BigInt(other), true);
    view.setBigUint64(48, BigInt(lastUsable), true);
    view.setBigUint64(72, BigInt(entriesAt), true);
    view.setUint32(88, crc32(entries.subarray(0, view.getUint32(80, true) * 128)), true);
    view.setUint32(16, headerCrc(header), true);
    return header;
  };
  const backup = new Uint8Array(BACKUP_SECTORS * SECTOR);
  backup.set(entries);
  backup.set(makeHeader(deviceSectors - 1, 1, deviceSectors - BACKUP_SECTORS), entries.length);
  out.set(makeHeader(1, deviceSectors - 1, 2), SECTOR);
  viewOf(out).setUint32(446 + 12, Math.min(deviceSectors - 1, 0xffffffff), true);
  return { primary: out, backup, backupStart: deviceSectors - BACKUP_SECTORS };
}
