import assert from "node:assert/strict";
import { test } from "node:test";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { parseTagsWithCategories, assignCategoryColors } = require("../js/tags.js");

// Charge tags-data.js (script classique attribuant window.PD.tagsRawText) dans
// un contexte global minimal pour en extraire le texte brut sans dupliquer la
// logique d'extraction de global dans ce test.
const tagsDataSource = readFileSync(new URL("../js/tags-data.js", import.meta.url), "utf-8");
const sandbox = {};
new Function("window", "globalThis", tagsDataSource)(sandbox, sandbox);
const rawText = sandbox.PD.tagsRawText;

const pyCategories = JSON.parse(readFileSync("/tmp/py_tags_categories.json", "utf-8"));

test("parseTagsWithCategories matches tags_store.load_tags_with_categories exactly", () => {
  const { categories } = parseTagsWithCategories(rawText);
  assert.equal(Object.keys(categories).length, Object.keys(pyCategories).length);
  for (const [tag, category] of Object.entries(pyCategories)) {
    assert.equal(categories[tag], category, `catégorie de "${tag}"`);
  }
});

test("assignCategoryColors cycles through the palette by first-appearance order", () => {
  const colors = assignCategoryColors(["A", "B", "A", "C"]);
  assert.equal(Object.keys(colors).length, 3);
  assert.notEqual(colors.A, colors.B);
  assert.notEqual(colors.B, colors.C);
});
