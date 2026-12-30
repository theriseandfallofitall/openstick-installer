// One Qualcomm 9008 stick over WebUSB.
export const EDL_FILTER = { vendorId: 0x05c6, productId: 0x9008 };
export const MIB = 1024 * 1024;

export class TimeoutError extends Error {}

export class UsbLink {
  constructor(device) {
    this.device = device;
    this.pending = null; // a read that has not finished: WebUSB cannot cancel one, so the next read takes it
    this.rest = new Uint8Array(0);
    this.opened = false;
  }

  async open() {
    await this.device.open();
    if (!this.device.configuration) await this.device.selectConfiguration(1);
    const usbInterface = this.device.configuration.interfaces[0];
    const { endpoints } = usbInterface.alternates[0];
    const bulk = (direction) => endpoints.find((e) => e.type === "bulk" && e.direction === direction);
    if (!bulk("in") || !bulk("out")) throw new Error("This is not a stick in flash mode.");
    this.in = bulk("in").endpointNumber;
    this.out = bulk("out").endpointNumber;
    await this.device.claimInterface(usbInterface.interfaceNumber);
    this.opened = true;
  }

  async close() {
    try {
      await this.device.close();
    } catch {
      // It is already gone
    }
  }

  /** Start the connection afresh, without unplugging. A read that is still waiting ends here. */
  async reopen() {
    await this.close();
    this.pending = null;
    this.rest = new Uint8Array(0);
    await this.open();
  }

  /** What the stick sends next, in one USB transfer. `size` must be a multiple of 512. */
  async receive(timeout, size = 16384) {
    if (this.rest.length) {
      const rest = this.rest;
      this.rest = new Uint8Array(0);
      return rest;
    }
    this.pending ??= this.device.transferIn(this.in, size);
    const { pending } = this;
    const result = await withTimeout(pending, timeout);
    if (this.pending === pending) this.pending = null;
    if (result.status !== "ok") throw new Error(`USB read failed: ${result.status}`);
    const { data } = result;
    return new Uint8Array(data.buffer, data.byteOffset, data.byteLength);
  }

  /** Give back bytes that belong to the next read. */
  unread(bytes) {
    if (bytes.length) this.rest = concat([bytes, this.rest]);
  }

  async receiveExactly(length, timeout) {
    const out = new Uint8Array(length);
    let done = 0;
    while (done < length) {
      const wanted = Math.min(Math.ceil((length - done) / 512) * 512, MIB);
      const got = await this.receive(timeout, wanted);
      const used = Math.min(got.length, length - done);
      out.set(got.subarray(0, used), done);
      done += used;
      this.unread(got.subarray(used));
    }
    return out;
  }

  async send(bytes, timeout = 30000) {
    const result = await withTimeout(this.device.transferOut(this.out, bytes), timeout);
    if (result.status !== "ok" || result.bytesWritten !== bytes.length) {
      throw new Error(`USB write failed: ${result.status}`);
    }
  }
}

export function concat(parts) {
  const out = new Uint8Array(parts.reduce((sum, part) => sum + part.length, 0));
  let at = 0;
  for (const part of parts) {
    out.set(part, at);
    at += part.length;
  }
  return out;
}

export function withTimeout(promise, ms) {
  let timer;
  const late = new Promise((_, reject) => {
    timer = setTimeout(() => reject(new TimeoutError("The stick stopped answering.")), ms);
  });
  return Promise.race([promise, late]).finally(() => clearTimeout(timer));
}
