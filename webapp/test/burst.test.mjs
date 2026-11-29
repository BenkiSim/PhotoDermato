import assert from "node:assert/strict";
import { test } from "node:test";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { computeTimeClusters, orderedBursts } = require("../js/burst.js");

function photo(name, isoDate) {
  return { name, captureDate: isoDate ? new Date(isoDate) : null };
}

test("computeTimeClusters groups photos within the gap, splits beyond it", () => {
  const photos = [
    photo("a", "2026-07-06T10:00:00"),
    photo("b", "2026-07-06T10:03:00"), // +3min : même groupe
    photo("c", "2026-07-06T10:20:00"), // +17min : nouveau groupe
    photo("d", null), // sans date : ignorée
  ];
  const clusters = computeTimeClusters(photos);
  assert.equal(clusters.length, 2);
  assert.deepEqual(
    clusters.map((c) => c.map((p) => p.name)),
    [["a", "b"], ["c"]],
  );
});

test("computeTimeClusters keeps photos exactly at the gap boundary together", () => {
  const photos = [photo("a", "2026-07-06T10:00:00"), photo("b", "2026-07-06T10:05:00")];
  const clusters = computeTimeClusters(photos, 5);
  assert.equal(clusters.length, 1);
  assert.equal(clusters[0].length, 2);
});

test("orderedBursts drops singleton clusters and orders by display position", () => {
  const photos = [
    photo("old1", "2026-07-06T08:00:00"),
    photo("old2", "2026-07-06T08:02:00"),
    photo("lone", "2026-07-06T09:00:00"),
    photo("new1", "2026-07-06T10:00:00"),
    photo("new2", "2026-07-06T10:01:00"),
  ];
  // Ordre d'affichage : le plus récent en premier (comme le tri par défaut
  // de l'appli), indépendant de l'ordre chronologique des dates.
  const displayOrder = ["new1", "new2", "lone", "old1", "old2"];
  const displayIndexOf = (name) => displayOrder.indexOf(name);

  const bursts = orderedBursts(photos, displayIndexOf);
  assert.equal(bursts.length, 2);
  assert.deepEqual(
    bursts.map((c) => c.map((p) => p.name).sort()),
    [["new1", "new2"], ["old1", "old2"]],
  );
});
