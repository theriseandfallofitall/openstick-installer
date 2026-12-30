// Reading one large file out of a zip, and writing a small uncompressed one.
import { crc32 } from "./partitions.js";
import { concat } from "./usb.js";

const viewOf = (bytes) => new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
const slice = async (blob, start, end) => new Uint8Array(await blob.slice(start, end).arrayBuffer());

/** Python writes sizes from 2 GB as zip64: the normal field is full of ones, and an extra field has the number. */
function realSizes(sizes, extra) {
  for (let p = 0; p + 4 <= extra.length;) {
    const view = viewOf(extra.subarray(p));
    const length = view.getUint16(2, true);
    if (view.getUint16(0, true) === 1) {
      let at = 4;
      for (const key of ["size", "packed", "at"]) { // always in this order
        if (sizes[key] !== 0xffffffff) continue;
        sizes[key] = Number(view.getBigUint64(at, true));
        at += 8;
      }
    }
    p += 4 + length;
  }
  return sizes;
}

export async function listZip(blob) {
  const tail = await slice(blob, Math.max(0, blob.size - 65557), blob.size);
  let at = tail.length - 22;
  while (at >= 0 && viewOf(tail).getUint32(at, true) !== 0x06054b50) at--;
  if (at < 0) throw new Error("This is not a complete zip file. Download it again.");
  const end = viewOf(tail.subarray(at));
  const directoryAt = end.getUint32(16, true);
  const directory = await slice(blob, directoryAt, directoryAt + end.getUint32(12, true));
  const files = new Map();
  for (let p = 0; p + 46 <= directory.length;) {
    const view = viewOf(directory.subarray(p));
    if (view.getUint32(0, true) !== 0x02014b50) throw new Error("The zip file is damaged.");
    const nameLength = view.getUint16(28, true);
    const extraLength = view.getUint16(30, true);
    const extra = directory.subarray(p + 46 + nameLength, p + 46 + nameLength + extraLength);
    files.set(new TextDecoder().decode(directory.subarray(p + 46, p + 46 + nameLength)), {
      method: view.getUint16(10, true), crc: view.getUint32(16, true),
      ...realSizes({ size: view.getUint32(24, true), packed: view.getUint32(20, true), at: view.getUint32(42, true) }, extra),
    });
    p += 46 + nameLength + extraLength + view.getUint16(32, true);
  }
  return files;
}

/** A stream of the file's content. It fails at the end if the content is damaged. */
export async function openZipFile(blob, file) {
  const local = viewOf(await slice(blob, file.at, file.at + 30));
  if (local.getUint32(0, true) !== 0x04034b50) throw new Error("The zip file is damaged.");
  const start = file.at + 30 + local.getUint16(26, true) + local.getUint16(28, true);
  let stream = blob.slice(start, start + file.packed).stream();
  if (file.method === 8) stream = stream.pipeThrough(new DecompressionStream("deflate-raw"));
  else if (file.method !== 0) throw new Error("This kind of zip file is not supported.");
  let [crc, size] = [0, 0];
  return stream.pipeThrough(new TransformStream({
    transform(chunk, controller) {
      crc = crc32(chunk, crc);
      size += chunk.length;
      controller.enqueue(chunk);
    },
    flush() {
      if (crc !== file.crc || size !== file.size) throw new Error("The file is damaged. Download it again.");
    },
  }));
}

export function makeZip(files) {
  const [parts, directory] = [[], []];
  let offset = 0;
  for (const [name, bytes] of files) {
    const nameBytes = new TextEncoder().encode(name);
    const shared = new Uint8Array(26); // the part that both headers have
    const view = viewOf(shared);
    view.setUint16(0, 20, true);
    view.setUint16(8, 0x21, true); // 1 January 1980
    view.setUint32(10, crc32(bytes), true);
    view.setUint32(14, bytes.length, true);
    view.setUint32(18, bytes.length, true);
    view.setUint16(22, nameBytes.length, true);
    const start = new Uint8Array(4);
    viewOf(start).setUint32(0, offset, true);
    parts.push(Uint8Array.of(0x50, 0x4b, 3, 4), shared, nameBytes, bytes);
    directory.push(Uint8Array.of(0x50, 0x4b, 1, 2, 20, 0), shared, new Uint8Array(10), start, nameBytes);
    offset += 30 + nameBytes.length + bytes.length;
  }
  const entries = concat(directory);
  const end = new Uint8Array(22);
  const view = viewOf(end);
  view.setUint32(0, 0x06054b50, true);
  view.setUint16(8, files.size, true);
  view.setUint16(10, files.size, true);
  view.setUint32(12, entries.length, true);
  view.setUint32(16, offset, true);
  return new Blob([...parts, entries, end]);
}
