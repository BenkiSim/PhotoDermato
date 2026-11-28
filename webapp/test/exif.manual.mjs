import { readFile } from "node:fs/promises";
import assert from "node:assert/strict";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { readCaptureDate } = require("../js/exif.js");

async function loadAsFile(path, name) {
  const buf = await readFile(path);
  return new File([buf], name, { type: "image/jpeg" });
}

const withDate = await loadAsFile("/tmp/test_exif.jpg", "test_exif.jpg");
const date1 = await readCaptureDate(withDate);
assert.ok(date1, "expected a date for test_exif.jpg");
assert.equal(date1.getFullYear(), 2026);
assert.equal(date1.getMonth(), 6); // juillet = index 6
assert.equal(date1.getDate(), 6);
assert.equal(date1.getHours(), 14);
assert.equal(date1.getMinutes(), 30);
console.log("OK: DateTimeOriginal lu correctement ->", date1.toISOString());

const withoutExif = await loadAsFile("/tmp/test_no_exif.jpg", "test_no_exif.jpg");
const date2 = await readCaptureDate(withoutExif);
assert.equal(date2, null);
console.log("OK: image sans EXIF -> null");

const ifd0Only = await loadAsFile("/tmp/test_ifd0_only.jpg", "test_ifd0_only.jpg");
const date3 = await readCaptureDate(ifd0Only);
assert.ok(date3, "expected a date for test_ifd0_only.jpg");
assert.equal(date3.getFullYear(), 2025);
assert.equal(date3.getMonth(), 0);
assert.equal(date3.getDate(), 15);
console.log("OK: repli sur IFD0 DateTime ->", date3.toISOString());

console.log("Tous les tests EXIF manuels sont passés.");
