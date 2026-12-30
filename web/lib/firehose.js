// Firehose: reading and writing the stick's storage through the loader.
import { MIB, TimeoutError, concat } from "./usb.js";

export const SECTOR = 512;
const COMMAND_SECTORS = (32 * MIB) / SECTOR;

export class Firehose {
  constructor(link, log = () => {}) {
    this.link = link;
    this.log = log;
    this.payload = MIB;
  }

  async #command(name, attributes = {}) {
    const text = Object.entries(attributes).map(([key, value]) => ` ${key}="${value}"`).join("");
    await this.link.send(new TextEncoder().encode(`<?xml version="1.0" ?><data><${name}${text} /></data>`));
  }

  /** The next <response>, as an object. Log lines before it go to the log. */
  async #response(timeout = 30000) {
    let bytes = new Uint8Array(0);
    for (;;) {
      bytes = concat([bytes, await this.link.receive(timeout)]);
      const text = new TextDecoder("latin1").decode(bytes); // one character for each byte
      const at = text.search(/<response\s/);
      const end = at < 0 ? -1 : text.indexOf("</data>", at);
      if (end < 0) {
        if (bytes.length > MIB) throw new Error("The stick's answer makes no sense. Unplug it and start again.");
        continue;
      }
      for (const [, line] of text.slice(0, end).matchAll(/<log\s+value="([^"]*)"/g)) this.log(line);
      const rest = bytes.subarray(end + "</data>".length);
      // Data comes in whole sectors. A few blank bytes only pad the message.
      if (rest.length >= SECTOR || rest.some((byte) => ![0, 9, 10, 13, 32].includes(byte))) this.link.unread(rest);
      const tag = text.slice(at, text.indexOf(">", at));
      return Object.fromEntries([...tag.matchAll(/([\w-]+)="([^"]*)"/g)].map(([, key, value]) => [key, value]));
    }
  }

  async #drain() {
    try {
      for (;;) await this.link.receive(700);
    } catch (error) {
      if (!(error instanceof TimeoutError)) throw error;
    }
  }

  async configure() {
    await this.#drain(); // the loader's greeting
    // A loader that has only just started may miss the first tries, or answer several at once
    for (let attempt = 1; attempt <= 5; attempt++) {
      await this.#command("configure", {
        MemoryName: "eMMC", Verbose: 0, AlwaysValidate: 0, MaxDigestTableSizeInBytes: 2048,
        MaxPayloadSizeToTargetInBytes: this.payload, ZLPAwareHost: 1, SkipStorageInit: 0, SkipWrite: 0,
      });
      let answer;
      try {
        answer = await this.#response(3000);
      } catch (error) {
        if (!(error instanceof TimeoutError) || attempt > 1) throw error;
        this.log("no answer to the settings yet");
        continue;
      }
      const size = Number(answer.MaxPayloadSizeToTargetInBytes) || this.payload;
      if (size >= SECTOR && size < this.payload) this.payload = size - (size % SECTOR);
      if (answer.value === "ACK") return this.#drain();
    }
    throw new Error("The loader did not accept the settings. Unplug the stick and start again.");
  }

  async #transfer(name, start, count) {
    await this.#command(name, {
      SECTOR_SIZE_IN_BYTES: SECTOR, num_partition_sectors: count, physical_partition_number: 0, start_sector: start,
    });
    const answer = await this.#response();
    if (answer.value !== "ACK" || answer.rawmode !== "true") throw new Error(`The stick refused to ${name} sector ${start}.`);
  }

  async #finish(name, start) {
    const answer = await this.#response(60000);
    if (answer.value !== "ACK") throw new Error(`The stick reported an error at sector ${start} (${name}).`);
  }

  /** Yields the content of `count` sectors in pieces of up to 1 MB. */
  async *read(start, count) {
    for (let done = 0; done < count;) {
      const now = Math.min(count - done, COMMAND_SECTORS);
      await this.#transfer("read", start + done, now);
      for (let left = now * SECTOR; left > 0;) {
        const piece = await this.link.receiveExactly(Math.min(left, MIB), 20000);
        left -= piece.length;
        yield piece;
      }
      await this.#finish("read", start + done);
      done += now;
    }
  }

  async readAll(start, count) {
    const parts = [];
    for await (const part of this.read(start, count)) parts.push(part);
    return concat(parts);
  }

  /** Write bytes, a whole number of sectors, at `start`. */
  async write(start, bytes) {
    if (bytes.length % SECTOR) throw new Error("Only whole sectors can be written.");
    for (let at = 0; at < bytes.length;) {
      const part = bytes.subarray(at, at + COMMAND_SECTORS * SECTOR);
      await this.#transfer("program", start + at / SECTOR, part.length / SECTOR);
      for (let sent = 0; sent < part.length; sent += this.payload) {
        await this.link.send(part.slice(sent, sent + this.payload));
        await this.link.send(new Uint8Array(0));
      }
      await this.#finish("program", start + at / SECTOR);
      at += part.length;
    }
  }

  async restart() {
    await this.#command("power", { value: "reset" });
    try {
      await this.#response(3000);
    } catch {
      // It may be gone before it answers
    }
  }
}
