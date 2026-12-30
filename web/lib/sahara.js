// Sahara: the protocol of the chip's built-in flash mode. It is only used to start the loader.
import { TimeoutError } from "./usb.js";

const HELLO = 0x1, HELLO_RESPONSE = 0x2, READ = 0x3, END = 0x4, DONE = 0x5, DONE_RESPONSE = 0x6, READ_64 = 0x12;

const words = (...values) => new Uint8Array(new Uint32Array(values).buffer); // little-endian, as every browser is

/** Send the loader. Returns false if a loader is already running, from an earlier try. */
export async function startLoader(link, loader, log = () => {}, timeout = 5000) {
  let packet;
  try {
    packet = await link.receive(3000);
  } catch (error) {
    if (error instanceof TimeoutError) return false;
    throw error;
  }
  if (new TextDecoder().decode(packet.subarray(0, 5)) === "<?xml") {
    link.unread(packet);
    return false;
  }
  log("the chip said hello");
  for (;;) {
    const view = new DataView(packet.buffer, packet.byteOffset, packet.byteLength);
    const command = packet.length >= 8 ? view.getUint32(0, true) : 0;
    if (command === HELLO) {
      await link.send(words(HELLO_RESPONSE, 0x30, view.getUint32(8, true), 1, 0, 0, 0, 0, 0, 0, 0, 0));
    } else if (command === READ || command === READ_64) {
      const [offset, length] = command === READ
        ? [view.getUint32(12, true), view.getUint32(16, true)]
        : [Number(view.getBigUint64(16, true)), Number(view.getBigUint64(24, true))];
      if (offset + length > loader.length) throw new Error("The stick asked for more than the loader has.");
      await link.send(loader.slice(offset, offset + length));
    } else if (command === END) {
      const status = view.getUint32(12, true);
      if (status !== 0) throw new Error(`The stick refused the loader (code ${status}). Is it an MSM8916 stick?`);
      log("loader sent");
      await link.send(words(DONE, 8));
      return finish(link, timeout);
    } else {
      throw new Error("The stick sent something unexpected. Unplug it and start again.");
    }
    packet = await link.receive(timeout);
  }
}

/** The chip should say that it is done, but the loader may already be running and talk first, or nothing may come. */
async function finish(link, timeout) {
  try {
    const packet = await link.receive(timeout);
    if (packet[0] !== DONE_RESPONSE) link.unread(packet);
  } catch (error) {
    if (!(error instanceof TimeoutError)) throw error;
  }
  return true;
}
