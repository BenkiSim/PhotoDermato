import assert from "node:assert/strict";
import { test } from "node:test";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { sanitizeComponent, buildFolderName, uniqueFileName } = require("../js/naming.js");

test("sanitizeComponent keeps spaces and hyphens for readability", () => {
  assert.equal(sanitizeComponent("Dermatite atopique"), "Dermatite atopique");
  assert.equal(sanitizeComponent("pré-opératoire"), "pre-operatoire");
  assert.equal(sanitizeComponent(""), "");
});

test("sanitizeComponent strips only invalid filename chars", () => {
  assert.equal(sanitizeComponent('a/b\\c:d*e?f"g<h>i|j'), "abcdefghij");
  assert.equal(sanitizeComponent("post_op #2"), "post_op #2");
});

test("sanitizeComponent collapses multiple spaces", () => {
  assert.equal(sanitizeComponent("  trop   d'espaces  "), "trop d'espaces");
});

test("buildFolderName basic", () => {
  const name = buildFolderName("123456", ["Consultation", "Suivi"], new Date(2026, 6, 6));
  assert.equal(name, "Consultation_Suivi_06-07-2026_123456");
});

test("buildFolderName keeps multi-word tags readable", () => {
  const name = buildFolderName(
    "123456",
    ["Dermatite atopique", "///", "Molluscum contagiosum"],
    new Date(2026, 0, 2),
  );
  assert.equal(name, "Dermatite atopique_Molluscum contagiosum_02-01-2026_123456");
});

test("buildFolderName omits ipp component when missing", () => {
  const name = buildFolderName(null, ["Eczema"], new Date(2026, 6, 6));
  assert.equal(name, "Eczema_06-07-2026");
});

test("buildFolderName with no ipp and no tags keeps only date", () => {
  const name = buildFolderName("", [], new Date(2026, 6, 6));
  assert.equal(name, "06-07-2026");
});

test("uniqueFileName returns filename unchanged when free", async () => {
  const name = await uniqueFileName(async () => false, "a.jpg");
  assert.equal(name, "a.jpg");
});

test("uniqueFileName appends _1, _2... on collision", async () => {
  const taken = new Set(["a.jpg", "a_1.jpg"]);
  const name = await uniqueFileName(async (n) => taken.has(n), "a.jpg");
  assert.equal(name, "a_2.jpg");
});
