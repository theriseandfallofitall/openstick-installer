import * as flasher from "./lib/flasher.js";
import { EDL_FILTER, UsbLink } from "./lib/usb.js";

const $ = (id) => document.getElementById(id);
const state = { firehose: null, link: null, sectors: null, calibration: null, original: null, saved: false, busy: false };
let manifest = null;

function log(line) {
  $("log").textContent += `${new Date().toISOString().slice(11, 19)}  ${line}\n`;
}

function show(text, { part = null, error = false } = {}) {
  $("status").hidden = false;
  $("status").classList.toggle("error", error);
  if ($("message").textContent !== text) $("message").textContent = text;
  $("progress").hidden = part === null;
  if (part !== null) $("progress").value = part;
}

/** A progress callback that also says how long is left. */
function progressOf(label) {
  const started = Date.now();
  let last = 0;
  return (done, total) => {
    const now = Date.now();
    if (now - last < 500 && done < total) return;
    last = now;
    const seconds = ((now - started) / 1000) * (total / done - 1);
    const left = now - started < 10000 ? "" : seconds > 90 ? `, about ${Math.round(seconds / 60)} minutes left` : ", nearly done";
    show(`${label}: ${Math.floor((done / total) * 100)}%${left}`, { part: done / total });
  };
}

function refresh() {
  const { busy, firehose, saved, sectors } = state;
  $("connect").disabled = busy || !navigator.usb || !$("is-ufi003").checked;
  $("backup-full").disabled = $("backup-small").disabled = busy || !firehose || !state.calibration || !sectors;
  $("backup-open").disabled = busy || !firehose;
  $("flash-linux").disabled = $("flash-original").disabled = busy || !firehose || !saved;
  $("backup-step").classList.toggle("later", !firehose);
  $("flash-step").classList.toggle("later", !saved);
}

/** Run one step: one at a time, with the computer kept awake and errors shown. */
async function run(job) {
  if (state.busy) return;
  state.busy = true;
  refresh();
  const awake = await navigator.wakeLock?.request("screen").catch(() => null);
  try {
    await job();
  } catch (error) {
    if (error.name === "AbortError") show("Nothing was chosen.");
    else {
      log(`${error.name}: ${error.message}`);
      show(error.message, { error: true });
    }
  } finally {
    await awake?.release();
    state.busy = false;
    refresh();
  }
}

async function get(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`Could not download ${url} (${response.status}).`);
  return response;
}

function pickFile(accept) {
  return new Promise((resolve, reject) => {
    const input = Object.assign(document.createElement("input"), { type: "file", accept });
    input.onchange = () => resolve(input.files[0]);
    input.oncancel = () => reject(new DOMException("", "AbortError"));
    input.click();
  });
}

async function connect() {
  let device;
  try {
    device = await navigator.usb.requestDevice({ filters: [EDL_FILTER] });
  } catch (error) {
    if (error.name !== "NotFoundError") throw error;
    return show("No stick was chosen. If the list was empty, the stick is not in flash mode: unplug it, hold the button and plug it in again.");
  }
  show("Starting the stick…");
  await state.link?.close();
  Object.assign(state, { firehose: null, sectors: null, calibration: null, original: null, saved: false });
  state.link = new UsbLink(device);
  const loader = new Uint8Array(await (await get("loader.mbn")).arrayBuffer());
  let firehose;
  try {
    firehose = await flasher.connect(state.link, loader, log);
  } catch (error) {
    await state.link.close();
    if (["SecurityError", "NetworkError"].includes(error.name)) {
      log(`${error.name}: ${error.message}`);
      for (const id of ["windows", "linux"]) $(id).open = navigator.userAgent.toLowerCase().includes(id);
      throw new Error("The computer does not let the browser use the stick. Follow the driver step above, then try again.");
    }
    throw new Error(`${error.message} Unplug the stick, plug it in again with the button held, then click Connect.`);
  }
  const { table, sectors, isLinux } = await flasher.inspect(firehose);
  log(`storage: ${sectors} sectors, parts: ${table ? [...table.parts.keys()].join(" ") : "none"}`);
  Object.assign(state, { firehose, sectors });
  if (!table) return show("Connected. An earlier flash of this stick did not finish. In step 3, choose the backup you saved of this stick.");
  show("Reading the modem data…");
  try {
    state.calibration = await flasher.readCalibration(firehose, table);
  } catch (error) {
    log(error.message);
    return show("Connected, but the modem data on this stick is not usable. In step 3, choose a backup you have of this stick.", { error: true });
  }
  if (isLinux) {
    return show("Connected. This stick already runs Linux, so a new full backup cannot bring back the original system. Save the modem data, or choose a backup you have.");
  }
  show("Connected. Now save a backup.");
}

async function backUp(full) {
  const handle = await window.showSaveFilePicker({ suggestedName: full ? "ufi003-full-backup.bin" : "ufi003-modem-data.zip" });
  const file = await handle.createWritable();
  try {
    if (full) await flasher.backUp(state.firehose, state.sectors, file, progressOf("Saving the backup"));
    else await file.write(flasher.calibrationZip(state.calibration, state.sectors));
    show("Finishing the file…");
    await file.close();
  } catch (error) {
    await file.abort().catch(() => {});
    throw error;
  }
  const saved = await handle.getFile();
  const backup = await flasher.openBackup(saved); // proves that it can be used
  state.original = backup.isFull && !backup.isLinux ? saved : null;
  state.saved = true;
  show("The backup is saved and checked. Copy it to a second place, then go to step 4.");
}

async function openBackup() {
  const file = await pickFile(".bin,.zip");
  const backup = await flasher.openBackup(file);
  if (state.sectors && backup.sectors !== state.sectors) throw new Error("This backup is from a stick with a different size.");
  // The stick's own data is better than a file that might be from another stick
  state.calibration ??= backup.calibration;
  state.sectors ??= backup.sectors;
  state.original = backup.isFull && !backup.isLinux ? file : null;
  state.saved = true;
  show("The backup is fine. It must be from this same stick. Now go to step 4.");
}

async function hashOf(blob) {
  const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", await blob.arrayBuffer()));
  return [...hash].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}

async function linuxImage() {
  if (!manifest) return pickFile(".zip");
  const parts = [];
  const progress = progressOf("Downloading Linux");
  let done = 0;
  for (const part of manifest.parts) {
    for (let attempt = 1; ; attempt++) {
      try {
        const blob = await (await get(`image/${part.file}`)).blob();
        if (blob.size !== part.size || (await hashOf(blob)) !== part.sha256) throw new Error("The download is damaged.");
        parts.push(blob);
        break;
      } catch (error) {
        log(`${part.file}, attempt ${attempt}: ${error.message}`);
        if (attempt === 3) throw new Error("The download failed. Check your internet connection and try again. Nothing on the stick has changed.");
      }
    }
    done += part.size;
    progress(done, manifest.size);
  }
  return new Blob(parts);
}

async function flash(linux) {
  let source;
  if (linux) {
    source = await flasher.linuxSource(await linuxImage(), state.calibration, state.sectors);
    await flasher.checkSource(source, progressOf("Checking the image"));
  } else {
    state.original ??= await pickFile(".bin");
    try {
      source = await flasher.backupSource(state.original, state.sectors);
    } catch (error) {
      state.original = null;
      throw error;
    }
  }
  const progress = { write: progressOf("Writing"), check: null };
  try {
    await flasher.flash(state.firehose, source, (stage, done, total) => {
      progress[stage] ??= progressOf("Checking what was written");
      progress[stage](done, total);
    });
  } catch (error) {
    await state.link.close();
    state.firehose = null;
    log(`${error.name}: ${error.message}`);
    throw new Error(`${error.message} The flash did not finish, but you can start again: unplug the stick, plug it in with the button held, connect, and choose your backup in step 3.`);
  }
  await state.firehose.restart();
  await state.link.close();
  Object.assign(state, { firehose: null, saved: false });
  show(linux ? "Done. Everything was written and checked." : "Done. The original system is back. Unplug the stick and plug it in normally.");
  $("done").hidden = !linux;
  if (linux) $("done").scrollIntoView({ behavior: "smooth" });
}

$("is-ufi003").addEventListener("change", refresh);
$("connect").addEventListener("click", () => run(connect));
$("backup-full").addEventListener("click", () => run(() => backUp(true)));
$("backup-small").addEventListener("click", () => run(() => backUp(false)));
$("backup-open").addEventListener("click", () => run(openBackup));
$("flash-linux").addEventListener("click", () => run(() => flash(true)));
$("flash-original").addEventListener("click", () => run(() => flash(false)));
addEventListener("beforeunload", (event) => state.busy && event.preventDefault());
navigator.usb?.addEventListener("disconnect", ({ device }) => {
  if (device !== state.link?.device || !state.firehose || state.busy) return;
  Object.assign(state, { firehose: null, saved: false });
  show("The stick was unplugged. Plug it in again with the button held, then click Connect.");
  refresh();
});
$("not-started").hidden = true;
$("unsupported").hidden = Boolean(navigator.usb && window.showSaveFilePicker);
if (!window.showSaveFilePicker) $("is-ufi003").disabled = true;
refresh();
try {
  manifest = await (await get("image/manifest.json")).json();
  log(`image: ${manifest.name}, ${manifest.size} bytes`);
} catch {
  $("own-file").hidden = false;
}
