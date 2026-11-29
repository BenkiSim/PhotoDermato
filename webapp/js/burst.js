// Port JS de la détection de rafale dans main.py (_compute_time_clusters /
// _ordered_bursts) : regroupe les photos prises à moins de
// BURST_GAP_MINUTES d'intervalle, pour un repère visuel direct dans la
// liste et une sélection rapide groupe par groupe. Script classique (voir
// naming.js pour le pourquoi) : exposé en CommonJS pour les tests sous
// Node, ou sur window.PD.burst dans le navigateur.
(function (global) {
  const BURST_GAP_MINUTES = 5;

  /**
   * @param {Array<{name: string, captureDate: Date|null}>} photos
   * @returns {Array<Array<{name: string, captureDate: Date}>>} groupes de
   *   photos (datées uniquement) à moins de `gapMinutes` d'intervalle
   */
  function computeTimeClusters(photos, gapMinutes) {
    gapMinutes = gapMinutes == null ? BURST_GAP_MINUTES : gapMinutes;
    const dated = photos
      .filter((p) => p.captureDate)
      .slice()
      .sort((a, b) => a.captureDate.getTime() - b.captureDate.getTime());

    const gapMs = gapMinutes * 60 * 1000;
    const clusters = [];
    let current = [];
    let prevMs = null;
    for (const photo of dated) {
      const ms = photo.captureDate.getTime();
      if (prevMs !== null && ms - prevMs > gapMs) {
        clusters.push(current);
        current = [];
      }
      current.push(photo);
      prevMs = ms;
    }
    if (current.length) clusters.push(current);
    return clusters;
  }

  /**
   * Groupes de rafale (2 photos ou plus), dans l'ordre où ils apparaissent
   * dans la liste telle qu'affichée (pas forcément l'ordre chronologique).
   * @param {Array<{name: string, captureDate: Date|null}>} photos
   * @param {(name: string) => number} displayIndexOf position d'une photo
   *   dans l'ordre d'affichage actuel
   */
  function orderedBursts(photos, displayIndexOf, gapMinutes) {
    const clusters = computeTimeClusters(photos, gapMinutes).filter((c) => c.length >= 2);
    clusters.sort((a, b) => {
      const minA = Math.min(...a.map((p) => displayIndexOf(p.name)));
      const minB = Math.min(...b.map((p) => displayIndexOf(p.name)));
      return minA - minB;
    });
    return clusters;
  }

  const api = { BURST_GAP_MINUTES, computeTimeClusters, orderedBursts };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.PD = global.PD || {};
    global.PD.burst = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
