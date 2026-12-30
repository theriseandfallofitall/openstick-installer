import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it as test } from "node:test";
import { SETUP_SECTOR, canSetUp, checkAnswers, setupBlock, setupLines } from "../../web/lib/setup.js";

// tests/test_web_setup.py checks the same file against the installer
const CASES = JSON.parse(readFileSync(new URL("answers.json", import.meta.url), "utf8"));
const good = CASES[0].answers;

describe("web setup", () => {
  test("the lines are the installer's", () => {
    for (const { answers, lines } of CASES) {
      checkAnswers(answers);
      assert.equal(setupLines(answers), lines);
    }
  });

  test("the block says how long the answers are and what they add up to", async () => {
    const block = await setupBlock(good, 1767000000999);
    const [word, size, sum, now] = new TextDecoder().decode(block.subarray(0, 512)).split("\n")[0].split(" ");
    const lines = block.subarray(512, 512 + Number(size));
    assert.deepEqual([block.length, word, now], [8192, "OPENSTICK-SETUP-1", "1767000000"]);
    assert.equal(new TextDecoder().decode(lines), CASES[0].lines);
    assert.equal(Buffer.from(await crypto.subtle.digest("SHA-256", lines)).toString("hex"), sum);
    assert.ok(canSetUp(block));
    assert.ok(!canSetUp(new Uint8Array(512)));
    assert.equal(SETUP_SECTOR, 2048);
  });

  test("bad answers are refused", () => {
    for (const bad of [{ ssid: "" }, { ssid: "\u00e9".repeat(17) }, { wifi_password: "1234567" }, { wifi_password: "x".repeat(64) },
      { ssid: "a\nend=1" }, { login_password: "" }, { login_password: "a\nb" }, { samba_password: "" }, { rescue_ssid: "" }, { rescue_ssid: "caf\u00e9" }, { ssid: "Home", rescue_ssid: "Home" }, { rescue_password: " long enough" }, { rescue_password: "short" },
      { rescue_password: "openstick" }, { drive_name: "TOO LONG NAME" }]) {
      assert.throws(() => checkAnswers({ ...good, ...bad }), Error, JSON.stringify(bad));
    }
    checkAnswers({ ...good, wifi_password: "" }); // an open network
  });
});
