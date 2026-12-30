import * as flasher from "./lib/flasher.js";
import { checkAnswers, setupBlock } from "./lib/setup.js";
import { EDL_FILTER, UsbLink } from "./lib/usb.js";

const $ = (id) => document.getElementById(id);
const state = { firehose: null, link: null, sectors: null, calibration: null, original: null, own: null, saved: false, canChange: false, busy: false };
let manifest = null;

class Cancelled extends Error {}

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
  const { busy, firehose, saved } = state;
  $("connect").disabled = busy || !navigator.usb || !$("is-ufi003").checked;
  $("backup-full").disabled = $("backup-small").disabled = busy || !firehose || !state.own;
  $("backup-open").disabled = busy || !firehose;
  $("flash-linux").disabled = $("flash-original").disabled = busy || !firehose || !saved;
  $("settings-only").hidden = !state.canChange;
  $("settings-only").disabled = busy || !firehose;
  $("backup-step").classList.toggle("later", !firehose);
  $("flash-step").classList.toggle("later", !saved);
}

let awake = null;
async function keepAwake() { // the browser drops this whenever the page is hidden
  if (!state.busy || document.visibilityState !== "visible") return;
  const lock = await navigator.wakeLock?.request("screen").catch(() => null);
  if (state.busy) awake = lock;
  else await lock?.release();
}

/** What was chosen in step 4, or null if nothing was. */
function answersFromPage() {
  const on = (id) => $(id).checked;
  const desktop = on("desktop");
  const extras = ["updates", "samba", "tailscale", "browser"].filter((name) => on(name) && (name !== "browser" || desktop));
  const drive = desktop && on("drive");
  const answers = {
    ssid: on("wifi") ? $("ssid").value : null,
    wifi_password: on("wifi") ? $("wifi-password").value : "",
    rescue_ssid: on("rescue") ? $("rescue-ssid").value.trim() : null,
    rescue_password: on("rescue") ? $("rescue-password").value : "",
    desktop,
    drive,
    drive_name: drive ? $("drive-name").value.trim().toUpperCase() || "OPENSTICK" : "OPENSTICK",
    share: on("share"),
    login_password: on("login") ? $("login-password").value : null,
    extras,
    samba_password: extras.includes("samba") ? $("samba-password").value : "",
  };
  checkAnswers(answers);
  for (const [id, password] of [["rescue-password", answers.rescue_password], ["login-password", answers.login_password], ["samba-password", answers.samba_password]]) {
    if (password && password !== $(`${id}-again`).value) throw new Error("In step 4, the two new passwords are not the same. Type them again.");
  }
  return answers;
}

const anything = (answers) => answers.ssid || answers.rescue_ssid || answers.desktop || answers.share || answers.login_password || answers.extras.length;

const PASSWORDS = ["wifi-password", "rescue-password", "rescue-password-again", "login-password", "login-password-again", "samba-password", "samba-password-again"];

/** Show the fields that belong to what is ticked. */
function refreshSetup() {
  for (const box of document.querySelectorAll("[data-for]")) box.hidden = !$(box.dataset.for).checked;
  for (const id of PASSWORDS) $(id).type = $("show-passwords").checked ? "text" : "password";
  $("needs-internet").hidden = $("wifi").checked || !["updates", "samba", "tailscale", $("desktop").checked && "browser"].some((id) => id && $(id).checked);
}

/** Tell what happens next, for what was chosen. With `changed`, the stick keeps what was not chosen. */
function showDone(answers, changed = false) {
  const set = Boolean(anything(answers));
  $("done").hidden = false;
  $("done-title").textContent = changed ? "The new settings are on your stick" : "Linux is on your stick";
  $("done-setup").hidden = !set;
  $("done-desktop").hidden = !answers.drive;
  $("done-drive").textContent = answers.drive_name;
  $("done-wifi").hidden = !answers.ssid;
  $("done-ssid").textContent = answers.ssid ?? "";
  $("done-rescue").hidden = !answers.rescue_ssid;
  $("done-rescue-ssid").textContent = answers.rescue_ssid ?? "";
  $("done-hotspot").hidden = changed || Boolean(answers.ssid || answers.rescue_ssid);
  $("done-password").textContent = answers.login_password ? "the one you chose" : changed ? "the same as before" : "1";
  $("done-warning").hidden = changed || Boolean(answers.login_password);
  for (const id of PASSWORDS) $(id).value = "";
  $("done").scrollIntoView({ behavior: "smooth" });
}

/** Run one step: one at a time, with the computer kept awake and errors shown. */
async function run(job) {
  if (state.busy) return;
  state.busy = true;
  refresh();
  await keepAwake();
  try {
    await job();
  } catch (error) {
    if (error instanceof Cancelled) show("Nothing was chosen.");
    else {
      log(`${error.name}: ${error.message}`);
      show(error.message, { error: true });
    }
  } finally {
    state.busy = false;
    await awake?.release();
    awake = null;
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
    input.oncancel = () => reject(new Cancelled());
    input.click();
  });
}

// Which sticks have an unfinished flash, by a hash of their modem data, so that the right backup is used after it
const unfinished = () => JSON.parse(localStorage.getItem("unfinished") ?? "[]");
const keyOf = (calibration) => hashOf(new Blob([calibration.get("modemst1"), calibration.get("modemst2")]));
const remember = (keys) => localStorage.setItem("unfinished", JSON.stringify(keys));

async function disconnect() {
  await state.link?.close();
  Object.assign(state, { firehose: null, link: null, saved: false, canChange: false });
}

async function connect() {
  $("done").hidden = true;
  let device;
  try {
    device = await navigator.usb.requestDevice({ filters: [EDL_FILTER] });
  } catch (error) {
    if (error.name !== "NotFoundError") throw error;
    return show("No stick was chosen. If the list was empty, the stick is not in flash mode: unplug it, hold the button and plug it in again.");
  }
  show("Starting the stick…");
  await disconnect();
  Object.assign(state, { sectors: null, calibration: null, original: null, own: null });
  state.link = new UsbLink(device);
  const loader = new Uint8Array(await (await get("loader.mbn")).arrayBuffer());
  let firehose;
  try {
    firehose = await flasher.connect(state.link, loader, log);
  } catch (error) {
    await state.link.close();
    if (!state.link.opened && ["SecurityError", "NetworkError"].includes(error.name)) {
      log(`${error.name}: ${error.message}`);
      for (const id of ["windows", "linux"]) $(id).open = navigator.userAgent.toLowerCase().includes(id);
      throw new Error("The computer does not let the browser use the stick. Follow the driver step above, then try again.");
    }
    throw reconnect(error);
  }
  try {
    await look(firehose);
  } catch (error) {
    await disconnect();
    throw reconnect(error);
  }
}

const reconnect = (error) => {
  log(`${error.name}: ${error.message}`);
  return new Error(`The connection to the stick failed. Nothing on it has changed. Click Connect once more. If that fails too, unplug it, plug it in again with the button held, and click Connect. (${error.message})`);
};

async function look(firehose) {
  const { table, sectors, isLinux } = await flasher.inspect(firehose);
  log(`storage: ${sectors} sectors, parts: ${table ? [...table.parts.keys()].join(" ") : "none"}`);
  Object.assign(state, { firehose, sectors });
  if (!table) return show("Connected, but this stick has no usable partition table. That is normal after a flash that did not finish. In step 3, choose the backup you saved of this stick.");
  state.canChange = isLinux && (await flasher.readyForSetup(firehose));
  show("Reading the modem data…");
  try {
    state.own = state.calibration = await flasher.readCalibration(firehose, table);
  } catch (error) {
    if (!(error instanceof flasher.CalibrationError)) throw error;
    log(error.message);
    return show("Connected, but the modem data on this stick is not usable. In step 3, choose a backup you have of this stick.", { error: true });
  }
  if (isLinux) {
    return show("Connected. This stick already runs Linux, so a new full backup cannot bring back the original system. Save the modem data, or choose a backup you have.");
  }
  show("Connected. Now save a backup.");
}

async function backUp(full) {
  const handle = await window.showSaveFilePicker({ suggestedName: full ? "ufi003-full-backup.bin" : "ufi003-modem-data.zip" })
    .catch((error) => { throw error.name === "AbortError" ? new Cancelled() : error; });
  const file = await handle.createWritable();
  let checksum;
  try {
    if (full) checksum = await flasher.backUp(state.firehose, state.sectors, file, progressOf("Saving the backup"));
    else await file.write(flasher.calibrationZip(state.calibration, state.sectors));
    show("Finishing the file…");
    await file.close();
  } catch (error) {
    await file.abort().catch(() => {});
    await disconnect(); // the stick may still be sending
    throw new Error(`${error.message} The backup was not saved. Unplug the stick, plug it in with the button held, and connect again.`);
  }
  const saved = await handle.getFile();
  show("Checking the file…");
  const backup = await flasher.openBackup(saved);
  if (!flasher.sameCalibration(backup.calibration, state.calibration) || (full && (await flasher.checksum(saved)) !== checksum)) {
    throw new Error("The saved file is not the same as what is on the stick. Save the backup again.");
  }
  if (backup.isFull && !backup.isLinux) state.original = saved;
  state.saved = true;
  show("The backup is saved and checked. Copy it to a second place, then go to step 4.");
}

async function openBackup() {
  const file = await pickFile(".bin,.zip");
  const backup = await flasher.openBackup(file);
  if (state.sectors && backup.sectors !== state.sectors) throw new Error("This backup is from a stick with a different size.");
  const original = backup.isFull && !backup.isLinux ? file : null;
  if (state.own) {
    // The stick still has its own modem data. That is used, whatever stick the file is from
    state.original = original ?? state.original;
    if (flasher.sameStick(backup.calibration, state.own)) state.saved = true;
    if (state.saved) return show("The backup is fine. Now go to step 4.");
    return show("The file is fine, but its modem data is not the same as what is on this stick now. Click “Save only the modem data” first. This stick then keeps its own data, whatever you install.");
  }
  const known = unfinished().includes(await keyOf(backup.calibration));
  if (!known && !confirm("Is this backup from this same stick?\n\nThis page cannot tell. With another stick's backup, this stick gets the wrong IMEI and radio settings.")) {
    return show("Choose the backup that you saved of this stick.");
  }
  Object.assign(state, { calibration: backup.calibration, sectors: backup.sectors, original, saved: true });
  show("The backup is fine. Now go to step 4.");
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

async function changeSettings() {
  const answers = answersFromPage();
  if (!anything(answers)) throw new Error("Nothing is chosen in step 4.");
  const setup = await setupBlock(answers);
  try {
    await flasher.writeSetup(state.firehose, setup);
  } catch (error) {
    await disconnect();
    throw new Error(`${error.message} The settings were not changed. Unplug the stick, plug it in with the button held, and connect again.`);
  }
  await state.firehose.restart().catch((error) => log(`restart: ${error.message}`));
  await disconnect();
  show("Done. The stick uses the new settings at its next start.");
  showDone(answers, true);
}

async function flash(linux) {
  const fast = $("fast").checked;
  let [source, answers] = [null, null];
  if (linux) {
    answers = answersFromPage();
    const setup = anything(answers) ? await setupBlock(answers) : null;
    source = await flasher.linuxSource(await linuxImage(), state.calibration, state.sectors, { setup, fast, empty: manifest?.empty });
    await flasher.checkSource(source, progressOf("Checking the image"));
  } else {
    state.original ??= await pickFile(".bin");
    try {
      const { calibration } = await flasher.openBackup(state.original);
      const other = !flasher.sameStick(calibration, state.calibration);
      source = await flasher.backupSource(state.original, state.sectors, other ? state.calibration : null, { fast });
      if (other) log("The backup's modem data differs from this stick's, which is kept.");
    } catch (error) {
      state.original = null;
      throw error;
    }
  }
  show("Testing that the stick can be written…");
  try {
    await flasher.testWrite(state.firehose);
  } catch (error) {
    await disconnect();
    log(`${error.name}: ${error.message}`);
    throw new Error(`${error.message} The page stopped at a test, before it installed anything. Unplug the stick, plug it in with the button held, and connect again.`);
  }
  const key = await keyOf(state.calibration);
  remember([...new Set([...unfinished(), key])]);
  const progress = { write: progressOf("Writing"), check: null };
  try {
    await flasher.flash(state.firehose, source, (stage, done, total) => {
      progress[stage] ??= progressOf("Checking what was written");
      progress[stage](done, total);
    });
  } catch (error) {
    await disconnect();
    log(`${error.name}: ${error.message}`);
    throw new Error(`${error.message} The flash did not finish, but you can start again: unplug the stick, plug it in with the button held, connect, and choose your backup in step 3.`);
  }
  remember(unfinished().filter((other) => other !== key));
  await state.firehose.restart().catch((error) => log(`restart: ${error.message}`)); // it is unplugged next anyway
  await disconnect();
  show(linux ? "Done. Everything was written and checked." : "Done. The original system is back. Unplug the stick and plug it in normally.");
  if (linux) showDone(answers);
}

for (const photo of document.querySelectorAll(".photo")) {
  photo.addEventListener("click", () => {
    const { src, alt } = photo.querySelector("img");
    Object.assign($("large").querySelector("img"), { src, alt });
    $("large").showModal();
  });
}
$("large").addEventListener("click", () => $("large").close()); // anywhere, also beside the photo
$("is-ufi003").addEventListener("change", refresh);
$("connect").addEventListener("click", () => run(connect));
$("backup-full").addEventListener("click", () => run(() => backUp(true)));
$("backup-small").addEventListener("click", () => run(() => backUp(false)));
$("backup-open").addEventListener("click", () => run(openBackup));
$("flash-linux").addEventListener("click", () => run(() => flash(true)));
$("settings-only").addEventListener("click", () => run(changeSettings));
$("setup").addEventListener("change", refreshSetup);
refreshSetup();
$("flash-original").addEventListener("click", () => run(() => flash(false)));
document.addEventListener("visibilitychange", keepAwake);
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
