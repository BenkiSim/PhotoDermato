import assert from "node:assert/strict";
import { test } from "node:test";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { extractIpp } = require("../js/barcode.js");

test("extractIpp with capture group", () => {
  assert.equal(extractIpp(["123456789"], "^(\\d+)$"), "123456789");
});

test("extractIpp with prefix pattern", () => {
  assert.equal(extractIpp(["HOP-987654-A"], "HOP-(\\d+)-A"), "987654");
});

test("extractIpp returns null when no match", () => {
  assert.equal(extractIpp(["abc"], "^(\\d+)$"), null);
});

test("extractIpp returns null on invalid regex", () => {
  assert.equal(extractIpp(["123"], "(unclosed"), null);
});
