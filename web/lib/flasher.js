// The whole job: connect, back up, flash, check. No page code here, so that it can be tested.
import { Firehose, SECTOR } from "./firehose.js";
import { TABLE_SECTORS, crc32, fitTable, parseTable } from "./partitions.js";
import { freeSpace } from "./freespace.js";
import { startLoader } from "./sahara.js";
import { SETUP_SECTOR, canSetUp, checkHotspot } from "./setup.js";
import { MIB, TimeoutError, concat } from "./usb.js";
import { listZip, makeZip, openZipFile } from "./zip.js";

// What makes each stick unique: its IMEI and radio settings. The names are the same as in openstick/edl.py.
export const CALIBRATION = ["fsc", "fsg", "modem", "modemst1", "modemst2", "persist", "sec"];
const MAY_BE_BLANK = "fsc";

export async function connect(link, loader, log) {
  await link.open();
  const started = await startLoader(link, loader, log);
  log(started ? "loader started" : "no hello from the chip: a loader is already running");
  const firehose = new Firehose(link, log);
  // On a real stick, a loader that had just started stayed silent until the connection was opened again
  for (let round = 1; ; round++) {
    if (started || round > 1) await link.reopen();
    try {
      await firehose.configure();
      break;
    } catch (error) {
      if (!(error instanceof TimeoutError) || round === 4) throw error;
      log("the loader is silent, opening the connection again");
    }
  }
  log(`loader ready, ${firehose.payload} bytes at a time`);
  return firehose;
}

/** What is on the stick now. `table` is null after an interrupted flash. */
export async function inspect(firehose) {
  const table = parseTable(await firehose.readAll(0, TABLE_SECTORS));
  return { table, sectors: table?.sectors ?? null, isLinux: Boolean(table?.parts.has("rootfs")) };
}

/** The modem data itself is bad, which is not the same as a read that failed. */
export class CalibrationError extends Error {}

function checkCalibration(files) {
  for (const name of CALIBRATION) {
    const bytes = files.get(name);
    if (!bytes?.length) throw new CalibrationError(`The modem data is not complete: ${name} is missing.`);
    if (name !== MAY_BE_BLANK && bytes.every((byte) => byte === 0)) {
      throw new CalibrationError(`The modem data is not usable: ${name} is empty.`);
    }
  }
  return files;
}

async function calibrationFrom(table, read) {
  const files = new Map();
  for (const name of CALIBRATION) {
    const part = table.parts.get(name);
    if (part) files.set(name, await read(part.start, part.count));
  }
  return checkCalibration(files);
}

export function readCalibration(firehose, table) {
  return calibrationFrom(table, (start, count) => firehose.readAll(start, count));
}

export function calibrationZip(files, sectors) {
  const named = new Map([...files].map(([name, bytes]) => [`${name}.bin`, bytes]));
  named.set("stick.json", new TextEncoder().encode(JSON.stringify({ sectors })));
  return makeZip(named);
}

/** Modem data and storage size from either kind of backup this page makes. */
export async function openBackup(blob) {
  const table = parseTable(new Uint8Array(await blob.slice(0, TABLE_SECTORS * SECTOR).arrayBuffer()));
  if (table) {
    if (blob.size !== table.sectors * SECTOR) throw new Error("This backup is not complete.");
    const read = async (start, count) =>
      new Uint8Array(await blob.slice(start * SECTOR, (start + count) * SECTOR).arrayBuffer());
    return { calibration: await calibrationFrom(table, read), sectors: table.sectors, isFull: true, isLinux: table.parts.has("rootfs") };
  }
  const zip = await listZip(blob);
  const open = async (name) => {
    const file = zip.get(name);
    return file && new Uint8Array(await new Response(await openZipFile(blob, file)).arrayBuffer());
  };
  const files = new Map();
  for (const name of CALIBRATION) files.set(name, await open(`${name}.bin`));
  const info = await open("stick.json");
  if (!info) throw new Error("This file is not a backup made by this page.");
  return { calibration: checkCalibration(files), sectors: JSON.parse(new TextDecoder().decode(info)).sectors, isFull: false, isLinux: false };
}

/** The IMEI is in these two. They change while a stick is used, so a difference proves nothing. */
export const sameStick = (a, b) => ["modemst1", "modemst2"].some((name) => same(a.get(name), b.get(name)));

export const sameCalibration = (a, b) => CALIBRATION.every((name) => same(a.get(name), b.get(name)));

export async function checksum(blob) {
  let crc = 0;
  for (let at = 0; at < blob.size; at += 8 * MIB) crc = crc32(new Uint8Array(await blob.slice(at, at + 8 * MIB).arrayBuffer()), crc);
  return crc;
}

/** Copy the whole stick to `sink`, a writable file. Returns the checksum of what was read. */
export async function backUp(firehose, sectors, sink, progress = () => {}) {
  let [done, crc] = [0, 0];
  for await (const piece of firehose.read(0, sectors)) {
    crc = crc32(piece, crc);
    await sink.write(piece);
    done += piece.length;
    progress(done, sectors * SECTOR);
  }
  return crc;
}

/**
 * A Linux image from its zip, made to fit this stick and carrying its own modem data. `setup` is a block from
 * setupBlock(). A `fast` flash leaves out the free space listed in `empty` as [first sector, count], and what comes after
 * the image. Otherwise all of the stick is overwritten.
 */
export async function linuxSource(blob, calibration, deviceSectors, { setup = null, fast = false, empty = [] } = {}) {
  const file = (await listZip(blob)).get("full_emmc.bin");
  if (!file) throw new Error("There is no stick image in this file.");
  if (file.size % SECTOR) throw new Error("The image is not complete.");
  const reader = (await openZipFile(blob, file)).getReader();
  let head = new Uint8Array(0);
  const wanted = (setup ? SETUP_SECTOR + 1 : TABLE_SECTORS) * SECTOR;
  while (head.length < wanted) {
    const { value, done } = await reader.read();
    if (done) break;
    head = concat([head, value]);
  }
  await reader.cancel();
  const { parts } = parseTable(head) ?? {};
  const table = fitTable(head, deviceSectors);
  checkCalibration(calibration);
  const overlays = CALIBRATION.map((name) => {
    const part = parts.get(name);
    if (!part) throw new Error(`The image has no place for this stick's ${name}.`);
    const bytes = new Uint8Array(part.count * SECTOR);
    if (calibration.get(name).length > bytes.length) throw new Error(`This stick's ${name} does not fit in the image.`);
    bytes.set(calibration.get(name));
    return { at: part.start * SECTOR, bytes };
  });
  if (setup) {
    const at = SETUP_SECTOR * SECTOR;
    if (!canSetUp(head.subarray(at)) || [...parts.values()].some((part) => part.start * SECTOR < at + setup.length)) {
      throw new Error("This image is too old to set itself up. Get the newest one, or untick everything in step 4.");
    }
    checkHotspot(head.subarray(at), setup);
    overlays.push({ at, bytes: setup });
  }
  // The image ends with its own backup table, which is in the wrong place on a larger stick
  const end = [...parts.values()].reduce((max, part) => Math.max(max, part.start + part.count), 0) * SECTOR;
  const total = fast ? end : table.backupStart * SECTOR;
  return { ...table, end, total, overlays, empty: fast ? empty : [], open: () => openZipFile(blob, file) };
}

/**
 * A full backup, put back exactly as it was, or with `own` modem data if it may be from another stick. A `fast` flash leaves
 * out free space.
 */
export async function backupSource(blob, deviceSectors, own = null, { fast = false } = {}) {
  const head = new Uint8Array(await blob.slice(0, TABLE_SECTORS * SECTOR).arrayBuffer());
  const table = parseTable(head);
  if (!table) throw new Error("This is not a full backup of a stick.");
  if (table.parts.has("rootfs")) throw new Error("This is a backup of Linux, not of the original system.");
  if (blob.size !== table.sectors * SECTOR) throw new Error("This backup is not complete.");
  if (table.sectors !== deviceSectors) throw new Error("This backup is from a stick with a different size.");
  const backupStart = deviceSectors - 33;
  const backup = new Uint8Array(await blob.slice(backupStart * SECTOR).arrayBuffer());
  const overlays = [];
  for (const name of own ? CALIBRATION.filter((n) => n !== "modem") : []) { // modem is the original system's software
    const part = table.parts.get(name);
    if (!part || own.get(name).length !== part.count * SECTOR) throw new Error(`This stick's ${name} does not fit in the backup.`);
    overlays.push({ at: part.start * SECTOR, bytes: own.get(name) });
  }
  const end = backupStart * SECTOR;
  const empty = fast ? await freeSpace(blob, table.parts) : [];
  return { primary: head, backup, backupStart, end, total: end, overlays, empty, open: async () => blob.stream() };
}

/** Everything between the two partition tables, in pieces of 1 MB: {at, bytes}. */
async function* pieces(source) {
  const reader = (await source.open()).getReader();
  const first = TABLE_SECTORS * SECTOR;
  let buffer = new Uint8Array(MIB);
  let [filled, at] = [0, 0];
  const finish = (bytes) => {
    for (const overlay of source.overlays) {
      const from = Math.max(at, overlay.at);
      const to = Math.min(at + bytes.length, overlay.at + overlay.bytes.length);
      if (from < to) bytes.set(overlay.bytes.subarray(from - overlay.at, to - overlay.at), from - at);
    }
    const skip = Math.min(Math.max(0, first - at), bytes.length);
    const keep = Math.max(skip, Math.min(bytes.length, source.end - at));
    return { at: at + skip, bytes: bytes.subarray(skip, keep) };
  };
  for (;;) {
    const { value, done } = await reader.read(); // to the very end, because that is where damage shows
    if (done) break;
    for (let used = 0; used < value.length;) {
      const count = Math.min(value.length - used, MIB - filled);
      buffer.set(value.subarray(used, used + count), filled);
      used += count;
      filled += count;
      if (filled === MIB) {
        const piece = finish(buffer);
        if (piece.bytes.length) yield piece;
        at += MIB;
        filled = 0;
        buffer = new Uint8Array(MIB);
      }
    }
  }
  const piece = finish(buffer.subarray(0, filled));
  if (piece.bytes.length) yield piece;
  if (at + filled < source.end) throw new Error("The image is not complete.");
  // Old data after the end of the image
  for (let from = source.end; from < source.total;) {
    const to = Math.min((Math.floor(from / MIB) + 1) * MIB, source.total);
    yield { at: from, bytes: new Uint8Array(to - from) };
    from = to;
  }
}

/** Change the answers on a stick that already runs this Linux. It uses them at its next start. */
export async function writeSetup(firehose, setup) {
  const sector = await firehose.readAll(SETUP_SECTOR, 1);
  if (!canSetUp(sector)) throw new Error("The Linux on this stick is too old for this. Install Linux again.");
  checkHotspot(sector, setup);
  await firehose.write(SETUP_SECTOR, setup);
  if (!same(await firehose.readAll(SETUP_SECTOR, setup.length / SECTOR), setup)) throw new Error("The stick did not keep what was written.");
}

export const readyForSetup = async (firehose) => canSetUp(await firehose.readAll(SETUP_SECTOR, 1));

/** Free space, which a fast flash leaves as it is on the stick. Never anything with content. */
function isEmpty(source, { at, bytes }) {
  const [start, end] = [at / SECTOR, (at + bytes.length) / SECTOR];
  return source.empty.some(([first, count]) => first <= start && end <= first + count) && bytes.every((byte) => byte === 0);
}

const same = (a, b) => a.length === b.length && a.every((byte, i) => byte === b[i]);

/** Read the source to its end, so that damage shows before anything is written. */
export async function checkSource(source, progress = () => {}) {
  for await (const { at, bytes } of pieces(source)) progress(at + bytes.length, source.total);
}

/** Write the first 2 MB of the stick back to it, to see that writing works before anything is replaced. */
export async function testWrite(firehose) {
  const count = (2 * MIB) / SECTOR;
  const before = await firehose.readAll(0, count);
  await firehose.write(0, before);
  if (!same(await firehose.readAll(0, count), before)) throw new Error("The stick did not keep what was written.");
}

/**
 * Write a source and read all of it back. The stick has no partition table until everything else is right:
 * after an interruption, inspect() then says so, and nobody takes half-written modem data for the real thing.
 */
export async function flash(firehose, source, progress = () => {}) {
  await firehose.write(0, new Uint8Array(TABLE_SECTORS * SECTOR));
  for await (const piece of pieces(source)) {
    if (!isEmpty(source, piece)) await firehose.write(piece.at / SECTOR, piece.bytes);
    progress("write", piece.at + piece.bytes.length, source.total);
  }
  for await (const piece of pieces(source)) {
    const { at, bytes } = piece;
    if (!isEmpty(source, piece) && !same(await firehose.readAll(at / SECTOR, bytes.length / SECTOR), bytes)) {
      throw new Error(`The check failed near ${Math.round(at / MIB)} MB: the stick did not keep what was written.`);
    }
    progress("check", at + bytes.length, source.total);
  }

  for (const [start, bytes] of [[source.backupStart, source.backup], [0, source.primary]]) {
    await firehose.write(start, bytes);
    if (!same(await firehose.readAll(start, bytes.length / SECTOR), bytes)) {
      throw new Error("The check of the partition table failed.");
    }
  }
}
