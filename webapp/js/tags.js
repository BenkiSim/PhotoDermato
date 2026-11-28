// Port JS de tags_store.py (analyse de tags.txt) et de la palette de
// catégories de gui/theme.py. Script classique (voir naming.js pour le
// pourquoi) : exposé en CommonJS pour les tests sous Node, ou sur
// window.PD.tags dans le navigateur.
(function (global) {
  // Même palette que CATEGORY_PALETTE dans gui/theme.py, attribuée dans
  // l'ordre de première apparition des catégories (reproductible tant que
  // l'ordre des sections de tags.txt ne change pas).
  const CATEGORY_PALETTE = [
    "#7B5CA6",
    "#AE3B32",
    "#3E6E8E",
    "#A8671E",
    "#3F7D5C",
    "#A44768",
    "#6B6B3F",
    "#8A8578",
  ];

  // Même règle que tags_store.load_tags_with_categories : chaque tag
  // hérite du dernier en-tête "# ..." rencontré au-dessus de lui ;
  // "Autres" par défaut tant qu'aucun en-tête n'a été vu.
  function parseTagsWithCategories(rawText) {
    const categories = {};
    const order = []; // ordre d'apparition des tags, pour un affichage stable
    let currentCategory = "Autres";
    const seen = new Set();

    for (const rawLine of rawText.split("\n")) {
      const line = rawLine.trim();
      if (!line) continue;
      if (line.startsWith("#")) {
        const heading = line.replace(/^#+/, "").trim();
        if (heading) currentCategory = heading;
        continue;
      }
      if (!seen.has(line)) {
        categories[line] = currentCategory;
        seen.add(line);
        order.push(line);
      }
    }
    return { categories, order };
  }

  function assignCategoryColors(categories) {
    const colors = {};
    for (const category of categories) {
      if (!(category in colors)) {
        colors[category] = CATEGORY_PALETTE[Object.keys(colors).length % CATEGORY_PALETTE.length];
      }
    }
    return colors;
  }

  const api = { CATEGORY_PALETTE, parseTagsWithCategories, assignCategoryColors };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.PD = global.PD || {};
    global.PD.tags = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
