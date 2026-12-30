import assert from "node:assert/strict";
import { describe, it as test } from "node:test";
import { deflateRawSync } from "node:zlib";
import * as flasher from "../../web/lib/flasher.js";
import { SECTOR } from "../../web/lib/firehose.js";
import { crc32, parseTable } from "../../web/lib/partitions.js";
import { SETUP_SECTOR, setupBlock } from "../../web/lib/setup.js";
import { UsbLink } from "../../web/lib/usb.js";
import { listZip, makeZip, openZipFile } from "../../web/lib/zip.js";
import { FakeStick, makeDisk } from "./fake-stick.js";


const STICK = 24000; // sectors, about 12 MB
const UNIQUE = [["fsc", 2], ["fsg", 90], ["modem", 3000], ["modemst1", 90], ["modemst2", 90], ["persist", 200], ["sec", 32]];
const lay = (names, start) => names.map(([name, count]) => {
  const part = [name, start, count];
  start += count;
  return part;
});
const byte = (seed) => (name, at) => (at * 7 + name.length * 31 + seed + (at >> 9)) & 0xff;
const stock = () => makeDisk(STICK, lay([["boot", 64], ...UNIQUE.toReversed(), ["system", 9000]], 2048), byte(1));
const linux = () => makeDisk(16000, lay([...UNIQUE, ["boot", 64], ["rootfs", 10000]], 40), byte(99));

function zipOf(disk, name = "full_emmc.bin", zip64 = false) {
  // The page only writes uncompressed zips, but the image is a compressed one
  const packed = deflateRawSync(disk);
  const nameBytes = new TextEncoder().encode(name);
  const local = new DataView(new ArrayBuffer(30));
  const entry = new DataView(new ArrayBuffer(46));
  const end = new DataView(new ArrayBuffer(22));
  for (const [view, signature, at] of [[local, 0x04034b50, 8], [entry, 0x02014b50, 10]]) {
    view.setUint32(0, signature, true);
    view.setUint16(at, 8, true);
    view.setUint32(at + 6, crc32(disk), true);
    view.setUint32(at + 10, packed.length, true);
    view.setUint32(at + 14, disk.length, true);
    view.setUint16(at + 18, nameBytes.length, true);
  }
  end.setUint32(0, 0x06054b50, true);
  end.setUint32(12, 46 + nameBytes.length, true);
  end.setUint32(16, 30 + nameBytes.length + packed.length, true);
  const extra = new DataView(new ArrayBuffer(zip64 ? 20 : 0));
  if (zip64) {
    entry.setUint32(20, 0xffffffff, true);
    entry.setUint32(24, 0xffffffff, true);
    entry.setUint16(30, 20, true);
    extra.setUint16(0, 1, true);
    extra.setUint16(2, 16, true);
    extra.setBigUint64(4, BigInt(disk.length), true);
    extra.setBigUint64(12, BigInt(packed.length), true);
    end.setUint32(12, 46 + nameBytes.length + 20, true);
  }
  return new Blob([local, nameBytes, packed, entry, nameBytes, extra, end]);
}

async function start(disk, options) {
  const stick = new FakeStick(disk, options);
  const firehose = await flasher.connect(new UsbLink(stick), stick.loader, () => {});
  return { stick, firehose };
}
const part = (disk, name) => {
  const { start, count } = parseTable(disk).parts.get(name);
  return disk.slice(start * SECTOR, (start + count) * SECTOR);
};
const equal = (a, b, message) => assert.ok(Buffer.compare(Buffer.from(a), Buffer.from(b)) === 0, message);

// Each test mostly waits for the pretend stick, so they run side by side
describe("web flasher", { concurrency: true }, () => {
  for (const [name, options] of [["a new connection", {}], ["a smaller transfer size", { payload: 16384 }], ["a loader that is already running", { running: true }]]) {
    test(`Linux keeps this stick's own modem data: ${name}`, async () => {
      const before = stock();
      const image = linux();
      const { stick, firehose } = await start(before.slice(), options);
      const { table, sectors, isLinux } = await flasher.inspect(firehose);
      assert.deepEqual([sectors, isLinux], [STICK, false]);
      const calibration = await flasher.readCalibration(firehose, table);
      const source = await flasher.linuxSource(zipOf(image), calibration, sectors);
      await flasher.checkSource(source);
      await flasher.flash(firehose, source);
      await firehose.restart();
      for (const [unique] of UNIQUE) equal(part(stick.storage, unique), part(before, unique), unique);
      equal(part(stick.storage, "boot"), part(image, "boot"), "boot");
      const { start: at, count } = parseTable(image).parts.get("rootfs");
      equal(stick.storage.slice(at * SECTOR, (at + count) * SECTOR), part(image, "rootfs"), "rootfs");
      const end = Math.max(...[...parseTable(image).parts.values()].map((p) => p.start + p.count));
      assert.ok(stick.storage.subarray(end * SECTOR, (STICK - 33) * SECTOR).every((b) => b === 0), "old data is gone");
      const after = parseTable(stick.storage);
      assert.equal(after.parts.get("rootfs").start + after.parts.get("rootfs").count - 1, STICK - 34);
      assert.equal(after.sectors, STICK);
      assert.ok(stick.restarted);
    });
  }

  test("the setup answers and a fast flash", async () => {
    // Like the real image, with nothing before the first partition
    const image = makeDisk(18000, lay([...UNIQUE, ["boot", 64], ["rootfs", 10000]], 4096), byte(99));
    image.fill(0, 34 * SECTOR, 4096 * SECTOR);
    const { start: root } = parseTable(image).parts.get("rootfs");
    const answers = { ssid: "Home", wifi_password: "12345678", rescue_ssid: null, rescue_password: "", desktop: true, drive: true, drive_name: "OPENSTICK", share: false, login_password: "x", extras: [], samba_password: "" };
    const setup = await setupBlock(answers);
    const { stick, firehose } = await start(stock());
    const { table } = await flasher.inspect(firehose);
    const calibration = await flasher.readCalibration(firehose, table);
    await assert.rejects(flasher.linuxSource(zipOf(image), calibration, STICK, { setup }), /too old/);
    await assert.rejects(flasher.writeSetup(firehose, setup), /too old/);

    image.set(new TextEncoder().encode("OPENSTICK-SETUP-READY-1\n"), SETUP_SECTOR * SECTOR);
    const first = Math.ceil(root / 2048) * 2048 + 2048;
    const empty = [[first, 4096]];
    image.fill(0, first * SECTOR, (first + 4096) * SECTOR);
    image[(first + 2048) * SECTOR + 9] = 7; // the list is wrong here: this must be written
    stick.storage.fill(0xee, first * SECTOR, (first + 4096) * SECTOR);
    const source = await flasher.linuxSource(zipOf(image), calibration, STICK, { setup, fast: true, empty });
    await flasher.checkSource(source);
    await flasher.flash(firehose, source);
    const at = SETUP_SECTOR * SECTOR;
    equal(stick.storage.slice(at, at + setup.length), setup, "answers");
    assert.equal(stick.storage[(first + 2048) * SECTOR + 9], 7);
    assert.equal(stick.storage[first * SECTOR], 0xee, "empty space was skipped");

    // An older Linux would skip the hotspot without a word
    const hotspot = await setupBlock({ ...answers, ssid: null, rescue_ssid: "Mine", rescue_password: "long enough" });
    await assert.rejects(flasher.linuxSource(zipOf(image), calibration, STICK, { setup: hotspot }), /own hotspot/);
    stick.storage.set(new TextEncoder().encode("OPENSTICK-SETUP-READY-1\n"), at);
    await assert.rejects(flasher.writeSetup(firehose, hotspot), /own hotspot/);
    stick.storage.set(new TextEncoder().encode("OPENSTICK-SETUP-READY-2\n"), at);
    await flasher.writeSetup(firehose, hotspot);

    const other = await setupBlock({ ...answers, ssid: "Other" });
    await flasher.writeSetup(firehose, other);
    equal(stick.storage.slice(at, at + other.length), other, "new answers");
  });

  test("a full backup puts the stick back exactly", async () => {
    const before = stock();
    const { stick, firehose } = await start(before.slice());
    const parts = [];
    const checksum = await flasher.backUp(firehose, STICK, { write: async (piece) => parts.push(piece.slice()) });
    const backup = new Blob(parts);
    assert.equal(await flasher.checksum(backup), checksum);
    equal(new Uint8Array(await backup.arrayBuffer()), before, "backup");
    const opened = await flasher.openBackup(backup);
    assert.deepEqual([opened.isFull, opened.isLinux, opened.sectors], [true, false, STICK]);
    stick.storage.fill(0xee);
    await flasher.flash(firehose, await flasher.backupSource(backup, STICK));
    equal(stick.storage, before, "restored");
  });

  test("a loader that needs time to start is asked again", async () => {
    const { firehose } = await start(stock(), { deaf: 2, quiet: true, payload: 16384 });
    assert.equal(firehose.payload, 16384);
    assert.ok((await flasher.inspect(firehose)).table);
  });

  test("a loader that is silent until the connection is opened again", async () => {
    const { firehose } = await start(stock(), { stuck: true, quiet: true });
    assert.ok((await flasher.inspect(firehose)).table);
    const link = new UsbLink(new FakeStick(stock(), { running: true, deaf: 4 }));
    assert.ok((await flasher.inspect(await flasher.connect(link, new Uint8Array(1), () => {}))).table);
  });

  test("a failed read is not taken for bad modem data", async () => {
    const { stick, firehose } = await start(stock());
    const { table } = await flasher.inspect(firehose);
    stick.unplugged = true;
    await assert.rejects(flasher.readCalibration(firehose, table), (e) => !(e instanceof flasher.CalibrationError));
    const blank = stock();
    const { start: first, count } = parseTable(blank).parts.get("modemst1");
    blank.fill(0, first * SECTOR, (first + count) * SECTOR);
    const other = await start(blank);
    await assert.rejects(flasher.readCalibration(other.firehose, parseTable(blank)), flasher.CalibrationError);
  });

  test("the test write changes nothing, and shows when writing fails", async () => {
    const before = stock();
    const { stick, firehose } = await start(before.slice());
    await flasher.testWrite(firehose);
    equal(stick.storage, before, "after a good test");
    stick.unplugAt = 1048576;
    await assert.rejects(flasher.testWrite(firehose), /disconnected/);
    equal(stick.storage, before, "after a failed test");
  });

  test("another stick's backup does not replace this stick's own modem data", async () => {
    const [before, other] = [stock(), makeDisk(STICK, lay([["boot", 64], ...UNIQUE.toReversed(), ["system", 9000]], 2048), byte(50))];
    const { stick, firehose } = await start(before.slice());
    const own = await flasher.readCalibration(firehose, parseTable(before));
    const { calibration } = await flasher.openBackup(new Blob([other]));
    assert.equal(flasher.sameStick(calibration, own), false);
    assert.equal(flasher.sameStick(own, new Map([...calibration, ["modemst2", own.get("modemst2")]])), true);
    await flasher.flash(firehose, await flasher.backupSource(new Blob([other]), STICK, own));
    for (const [name] of UNIQUE) equal(part(stick.storage, name), part(name === "modem" ? other : before, name), name);
    equal(part(stick.storage, "system"), part(other, "system"), "system");
  });

  test("the small backup keeps the modem data and the stick's size", async () => {
    const { firehose } = await start(stock());
    const { table } = await flasher.inspect(firehose);
    const calibration = await flasher.readCalibration(firehose, table);
    const opened = await flasher.openBackup(flasher.calibrationZip(calibration, STICK));
    assert.equal(opened.sectors, STICK);
    for (const [name] of UNIQUE) equal(opened.calibration.get(name), calibration.get(name), name);
  });

  test("after an interruption the stick has no partition table, and the backup finishes the job", async () => {
    const before = stock();
    const first = await start(before.slice());
    const calibration = await flasher.readCalibration(first.firehose, parseTable(before));
    const saved = flasher.calibrationZip(calibration, STICK);
    first.stick.unplugAt = 4 * 1024 * 1024;
    const source = await flasher.linuxSource(zipOf(linux()), calibration, STICK);
    await assert.rejects(flasher.flash(first.firehose, source), /disconnected/);

    const { stick, firehose } = await start(first.stick.storage);
    const { table, sectors } = await flasher.inspect(firehose);
    assert.deepEqual([table, sectors], [null, null]);
    const backup = await flasher.openBackup(saved);
    await flasher.flash(firehose, await flasher.linuxSource(zipOf(linux()), backup.calibration, backup.sectors));
    for (const [name] of UNIQUE) equal(part(stick.storage, name), part(before, name), name);
  });

  test("a write that the stick loses is found, and leaves no partition table", async () => {
    const before = stock();
    const { stick, firehose } = await start(before.slice());
    const calibration = await flasher.readCalibration(firehose, parseTable(before));
    stick.loses = 3 * 1024 * 1024 + 700;
    await assert.rejects(flasher.flash(firehose, await flasher.linuxSource(zipOf(linux()), calibration, STICK)), /check failed near 3 MB/);
    assert.equal(parseTable(stick.storage), null);
  });

  test("a damaged download is found before anything is written", async () => {
    const image = linux();
    const good = new Uint8Array(await makeZip(new Map([["full_emmc.bin", image]])).arrayBuffer());
    good[good.length - 5000] ^= 1;
    const calibration = new Map(UNIQUE.map(([name]) => [name, part(image, name)]));
    const source = await flasher.linuxSource(new Blob([good]), calibration, STICK);
    await assert.rejects(flasher.checkSource(source), /damaged/);
  });

  test("wrong files and blank modem data are refused", async () => {
    const image = linux();
    const calibration = new Map(UNIQUE.map(([name]) => [name, part(image, name)]));
    await assert.rejects(flasher.linuxSource(zipOf(image), calibration, 12000), /too large/);
    await assert.rejects(flasher.linuxSource(zipOf(image, "other.bin"), calibration, STICK), /no stick image/);
    await assert.rejects(flasher.linuxSource(zipOf(image), new Map([...calibration, ["fsg", new Uint8Array(512)]]), STICK), /fsg is empty/);
    await assert.rejects(flasher.linuxSource(zipOf(image), new Map([...calibration].slice(1)), STICK), /fsc is missing/);
    await assert.rejects(flasher.backupSource(new Blob([image]), 16000), /backup of Linux/);
    await assert.rejects(flasher.backupSource(new Blob([stock()]), STICK + 1), /different size/);
    await assert.rejects(flasher.backupSource(new Blob([stock().slice(0, -512)]), STICK), /not complete/);
    await assert.rejects(flasher.openBackup(new Blob(["hello"])), /zip/);
  });

  test("a zip with sizes in the zip64 form, as Python writes from 2 GB", async () => {
    const image = linux();
    const blob = zipOf(image, "full_emmc.bin", true);
    const file = (await listZip(blob)).get("full_emmc.bin");
    assert.equal(file.size, image.length);
    equal(new Uint8Array(await new Response(await openZipFile(blob, file)).arrayBuffer()), image, "content");
  });

  test("zip files: what is written can be read", async () => {
    const blob = makeZip(new Map([["a.bin", Uint8Array.of(1, 2, 3)], ["b", new Uint8Array(0)]]));
    const files = await listZip(blob);
    assert.deepEqual([...files.keys()], ["a.bin", "b"]);
    const bytes = await new Response(await openZipFile(blob, files.get("a.bin"))).arrayBuffer();
    assert.deepEqual([...new Uint8Array(bytes)], [1, 2, 3]);
  });
});
