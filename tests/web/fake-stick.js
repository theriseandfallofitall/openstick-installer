// A pretend stick in flash mode, behind the same calls as a WebUSB device. It keeps to the USB rules that
// matter: one answer is one transfer, and a read never returns more than one transfer.
import { crc32 } from "../../web/lib/partitions.js";

export const SECTOR = 512;
const text = (bytes) => new TextDecoder("latin1").decode(bytes);

export class FakeStick {
  constructor(storage, { payload = 1048576, running = false, loader = new Uint8Array(3000).fill(7), deaf = 0, quiet = false, stuck = false } = {}) {
    Object.assign(this, { storage, payload, running, loader, deaf, quiet, stuck });
    this.received = new Uint8Array(loader.length);
    this.queue = [];
    this.waiting = null;
    this.program = null;
    this.restarted = false;
    this.configuration = {
      interfaces: [{ interfaceNumber: 0, alternates: [{ endpoints: [
        { type: "bulk", direction: "in", endpointNumber: 1 }, { type: "bulk", direction: "out", endpointNumber: 2 }] }] }],
    };
  }
  async open() {
    if (this.running) this.stuck = false; // a fresh connection helps
    if (!this.running) this.#words(1, 0x30, 2, 1, 0x400, 0, 0, 0, 0, 0, 0, 0);
  }
  async claimInterface() {}
  async close() {
    this.waiting?.reject(new Error("The transfer was cancelled."));
    this.waiting = null;
  }

  #words(...values) { this.#answer(new Uint8Array(new Uint32Array(values).buffer)); }
  #xml(body) { this.#answer(new TextEncoder().encode(`<?xml version="1.0" encoding="UTF-8" ?>\n<data>\n${body}\n</data>`)); }
  #answer(bytes) {
    this.queue.push(bytes);
    this.#serve();
  }
  #serve() {
    if (!this.waiting || !this.queue.length) return;
    const { size, resolve } = this.waiting;
    const bytes = this.queue.shift();
    if (bytes.length > size) this.queue.unshift(bytes.subarray(size));
    this.waiting = null;
    const part = bytes.slice(0, size);
    resolve({ status: "ok", data: new DataView(part.buffer) });
  }
  transferIn(_, size) {
    if (this.waiting) throw new Error("two reads at once");
    if (size % 512) throw new Error("a read has to be whole packets");
    return new Promise((resolve, reject) => {
      if (this.unplugged) return reject(new Error("The device was disconnected."));
      this.waiting = { size, resolve, reject };
      this.#serve();
    });
  }
  async transferOut(_, bytes) {
    if (this.unplugged) throw new Error("The device was disconnected.");
    bytes = bytes.slice();
    if (!bytes.length) return { status: "ok", bytesWritten: 0 }; // only ends a transfer
    if (!this.running) this.#sahara(bytes);
    else if (this.program) this.#data(bytes);
    else this.#command(text(bytes));
    return { status: "ok", bytesWritten: bytes.length };
  }

  #sahara(bytes) {
    const command = new DataView(bytes.buffer).getUint32(0, true);
    if (this.asked) {
      this.received.set(bytes, this.asked[0]);
      const next = this.asked[0] + bytes.length;
      this.asked = null;
      if (next < this.loader.length) this.#ask(next);
      else this.#words(4, 16, 13, this.received.every((b, i) => b === this.loader[i]) ? 0 : 5);
    } else if (command === 2) this.#ask(0);
    else if (command === 5) {
      this.running = true;
      if (this.quiet) return;
      this.#words(6, 12, 1);
      this.#xml('<log value="Chip serial num: 1234"/>');
    }
  }
  #ask(offset) {
    this.asked = [offset];
    this.#words(3, 20, 13, offset, Math.min(1024, this.loader.length - offset));
  }

  #command(xml) {
    if (this.stuck) return;
    const value = (name) => xml.match(new RegExp(`${name}="([^"]*)"`))?.[1];
    const [start, count] = [Number(value("start_sector")), Number(value("num_partition_sectors"))];
    const fits = (start + count) * SECTOR <= this.storage.length;
    if (this.deaf-- > 0) return; // a loader that has only just started
    if (xml.includes("<configure")) {
      const ok = Number(value("MaxPayloadSizeToTargetInBytes")) <= this.payload;
      this.#xml('<log value="Calling handler for configure"/>');
      this.#xml(`<response value="${ok ? "ACK" : "NAK"}" MemoryName="eMMC" MaxPayloadSizeToTargetInBytes="${this.payload}" />`);
    } else if (xml.includes("<read") && fits) {
      this.#xml('<response value="ACK" rawmode="true" />');
      const data = this.storage.slice(start * SECTOR, (start + count) * SECTOR);
      for (let at = 0; at < data.length; at += 65536) this.#answer(data.slice(at, at + 65536));
      this.#answer(new Uint8Array(0));
      this.#xml('<response value="ACK" rawmode="false" />');
    } else if (xml.includes("<program") && fits) {
      this.program = { at: start * SECTOR, left: count * SECTOR };
      this.#xml('<response value="ACK" rawmode="true" />');
    } else if (xml.includes("<power")) {
      this.restarted = true;
      this.#xml('<response value="ACK" />');
    } else this.#xml('<log value="ERROR: out of range"/><response value="NAK" rawmode="false" />');
  }
  #data(bytes) {
    if (bytes.length > this.payload) throw new Error("more than the stick can take at once");
    const { program } = this;
    if (program.at >= (this.unplugAt ?? Infinity)) {
      this.unplugged = true;
      throw new Error("The device was disconnected.");
    }
    if (!(this.loses >= program.at && this.loses < program.at + bytes.length)) this.storage.set(bytes, program.at);
    program.at += bytes.length;
    program.left -= bytes.length;
    if (program.left <= 0) {
      this.program = null;
      this.#xml('<response value="ACK" rawmode="false" />');
    }
  }
}

/** A disk with a valid partition table. `layout`: [name, first sector, sector count]. */
export function makeDisk(sectors, layout, fill) {
  const disk = new Uint8Array(sectors * SECTOR);
  const entries = disk.subarray(2 * SECTOR, 34 * SECTOR);
  const view = new DataView(entries.buffer, entries.byteOffset, entries.length);
  layout.forEach(([name, start, count], i) => {
    entries.fill(i + 1, i * 128, i * 128 + 32);
    view.setBigUint64(i * 128 + 32, BigInt(start), true);
    view.setBigUint64(i * 128 + 40, BigInt(start + count - 1), true);
    [...name].forEach((c, k) => view.setUint16(i * 128 + 56 + 2 * k, c.charCodeAt(0), true));
    for (let k = start * SECTOR; k < (start + count) * SECTOR; k++) disk[k] = fill(name, k);
  });
  const header = (current, other, at) => {
    const bytes = new Uint8Array(SECTOR);
    const h = new DataView(bytes.buffer);
    bytes.set(new TextEncoder().encode("EFI PART"));
    h.setUint32(8, 0x10000, true);
    h.setUint32(12, 92, true);
    [[24, current], [32, other], [40, 34], [48, sectors - 34], [72, at]].forEach(([o, v]) => h.setBigUint64(o, BigInt(v), true));
    h.setUint32(80, 128, true);
    h.setUint32(84, 128, true);
    h.setUint32(88, crc32(entries), true);
    h.setUint32(16, crc32(bytes.subarray(0, 92)), true);
    return bytes;
  };
  disk.set(header(1, sectors - 1, 2), SECTOR);
  disk.set(entries, (sectors - 33) * SECTOR);
  disk.set(header(sectors - 1, 1, sectors - 33), (sectors - 1) * SECTOR);
  disk.set([0x55, 0xaa], 510);
  return disk;
}
