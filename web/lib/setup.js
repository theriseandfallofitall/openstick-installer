// The questions of the installer's setup, as an answer for the stick's first start.
// The other side is scripts/image/openstick-web-setup.sh. The lines are those of SetupAnswers.to_lines()
// in openstick/dongle_setup.py.
export const SETUP_SECTOR = 2048; // before the first partition of the image, where nothing else is
const SECTOR = 512;
const SECTORS = 16;
const WORD = "OPENSTICK-SETUP-"; // followed by READY-1, or by 1 and the answers

const bytes = (text) => new TextEncoder().encode(text);

/** Throws an error that says what to change. */
export function checkAnswers(answers) {
  const { ssid, wifi_password: wifi, drive_name: drive, login_password: login, samba_password: samba, extras } = answers;
  const texts = [ssid, wifi, drive, login, samba].filter((text) => typeof text === "string");
  // eslint-disable-next-line no-control-regex
  if (texts.some((text) => /[\u0000-\u001f\u007f]/.test(text))) throw new Error("Names and passwords cannot have line breaks or tabs in them.");
  if (ssid !== null) {
    if (!ssid || bytes(ssid).length > 32) throw new Error("Type the name of your Wi-Fi network, up to 32 characters, or untick it.");
    if (wifi && (wifi.length < 8 || wifi.length > 63)) throw new Error("A Wi-Fi password has 8 to 63 characters.");
  }
  if (answers.desktop && answers.drive && !/^[A-Z0-9 _-]{1,11}$/.test(drive)) {
    throw new Error("The name of the USB drive can have up to 11 letters, numbers, spaces, - or _.");
  }
  if (extras.includes("samba") && !samba) throw new Error("Type a password for the shared folder, or untick it.");
  if (login !== null && !login) throw new Error("Type a new login password, or untick it.");
}

export function setupLines(answers) {
  const flag = (value) => (value ? "y" : "n");
  const lines = [];
  if (answers.ssid) lines.push(`ssid=${answers.ssid}`, `wifi_password=${answers.wifi_password}`);
  if (answers.login_password) lines.push(`login_password=${answers.login_password}`);
  lines.push(`desktop=${flag(answers.desktop)}`);
  if (answers.desktop) lines.push(`drive=${flag(answers.drive)}`);
  lines.push(`share=${flag(answers.share)}`);
  if (answers.extras.length) lines.push(`extras=${answers.extras.join(" ")}`);
  if (answers.extras.includes("samba")) lines.push(`samba_password=${answers.samba_password}`);
  if (answers.drive) lines.push(`drive_name=${answers.drive_name}`);
  return [...lines, "end=1", ""].join("\n");
}

/** What goes on the stick at SETUP_SECTOR. */
export async function setupBlock(answers, now = Date.now()) {
  checkAnswers(answers);
  const lines = bytes(setupLines(answers));
  const block = new Uint8Array(SECTORS * SECTOR);
  if (lines.length > block.length - SECTOR) throw new Error("The names and passwords are too long.");
  const hash = new Uint8Array(await crypto.subtle.digest("SHA-256", lines));
  const sum = [...hash].map((byte) => byte.toString(16).padStart(2, "0")).join("");
  block.set(bytes(`${WORD}1 ${lines.length} ${sum} ${Math.floor(now / 1000)}\n`));
  block.set(lines, SECTOR);
  return block;
}

/** Whether an image, or a stick, can use the answers. `sector` is what is at SETUP_SECTOR. */
export const canSetUp = (sector) => new TextDecoder("latin1").decode(sector.subarray(0, WORD.length)) === WORD;
