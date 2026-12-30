import assert from "node:assert/strict";
import test from "node:test";
import { isTime24, joinTime24, normalizeTime24, splitTime24, time24FieldHtml } from "./time24.js";

test("accepts only 24-hour HH:MM values", () => {
  assert.equal(isTime24("14:17"), true);
  assert.equal(isTime24("00:00"), true);
  assert.equal(isTime24("23:59"), true);
  assert.equal(isTime24("2:17 PM"), false);
  assert.equal(isTime24("14:17:00"), false);
  assert.equal(isTime24("24:00"), false);
});

test("normalizes stored working-hour values to HH:MM", () => {
  assert.equal(normalizeTime24("09:00:00"), "09:00");
  assert.equal(normalizeTime24("14:30"), "14:30");
  assert.equal(normalizeTime24("2:30 PM"), "");
});

test("joins hour and minute selects without AM/PM", () => {
  assert.equal(joinTime24("14", "17"), "14:17");
  assert.equal(joinTime24("9", "5"), "09:05");
  assert.equal(joinTime24("", "17"), "");
  assert.deepEqual(splitTime24("14:17"), { hour: "14", minute: "17" });
});

test("renders 00-23 and 00-59 selects", () => {
  const html = time24FieldHtml({ name: "start_time", value: "14:17", required: true });
  assert.match(html, /value="14" selected/);
  assert.match(html, /value="17" selected/);
  assert.match(html, /value="00"/);
  assert.match(html, /value="23"/);
  assert.match(html, /value="59"/);
  assert.doesNotMatch(html, /\bAM\b|\bPM\b|\bam\b|\bpm\b/);
  assert.doesNotMatch(html, /type="time"/);
});
