// Lecture de code-barre directement depuis une photo (celle montrant
// l'étiquette patient), pour préremplir l'IPP automatiquement — tout se
// passe dans le navigateur via la bibliothèque ZXing vendue localement
// (js/vendor/zxing.min.js), jamais d'envoi réseau. Script classique (voir
// naming.js pour le pourquoi) : exposé sur window.PD.barcode.
(function (global) {
  // Les photos de smartphone (12+ mégapixels) ralentissent inutilement la
  // lecture : un code-barre reste parfaitement lisible à une résolution
  // bien plus modeste. Même valeur que _MAX_SCAN_DIMENSION dans
  // barcode.py, pour un comportement cohérent entre les deux versions.
  const MAX_SCAN_DIMENSION = 1600;

  // Même règle que barcode.py::extract_ipp : le premier groupe capturé de
  // la regex si elle en a un, sinon la correspondance entière.
  function extractIpp(texts, pattern) {
    let regex;
    try {
      regex = new RegExp(pattern);
    } catch (err) {
      console.error("Regex IPP invalide :", pattern, err);
      return null;
    }
    for (const text of texts) {
      const match = regex.exec(text);
      if (match) return match.length > 1 ? match[1] : match[0];
    }
    return null;
  }

  async function downscaleToImageElement(file) {
    const bitmap = await createImageBitmap(file);
    const scale = Math.min(1, MAX_SCAN_DIMENSION / Math.max(bitmap.width, bitmap.height));
    const width = Math.round(bitmap.width * scale);
    const height = Math.round(bitmap.height * scale);

    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    ctx.drawImage(bitmap, 0, 0, width, height);
    bitmap.close();

    const dataUrl = canvas.toDataURL("image/png");
    const img = new Image();
    await new Promise((resolve, reject) => {
      img.onload = resolve;
      img.onerror = reject;
      img.src = dataUrl;
    });
    return img;
  }

  /**
   * Lit tous les codes-barres présents sur une photo. Renvoie un tableau
   * vide (jamais une exception) si la photo n'en contient pas, est
   * illisible, ou si la lecture échoue pour toute autre raison — un
   * décodeur ne doit jamais interrompre le flux de création de session.
   * @param {File} file
   * @returns {Promise<string[]>}
   */
  async function readBarcodeTexts(file) {
    try {
      const img = await downscaleToImageElement(file);
      const reader = new ZXing.BrowserMultiFormatReader();
      const result = await reader.decodeFromImageElement(img);
      return [result.getText()];
    } catch (err) {
      if (!(err instanceof ZXing.NotFoundException)) {
        console.warn("Lecture du code-barre impossible :", err);
      }
      return [];
    }
  }

  /**
   * Essaie chaque fichier dans l'ordre jusqu'à trouver un IPP valide
   * (regex `ippPattern`). Renvoie { ipp, fromFile } ou null si aucune des
   * photos ne contient de code-barre exploitable.
   * @param {File[]} files
   * @param {string} ippPattern
   */
  async function findIppInFiles(files, ippPattern) {
    for (const file of files) {
      const texts = await readBarcodeTexts(file);
      const ipp = extractIpp(texts, ippPattern);
      if (ipp) return { ipp, fromFile: file.name };
    }
    return null;
  }

  const api = { extractIpp, readBarcodeTexts, findIppInFiles };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.PD = global.PD || {};
    global.PD.barcode = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
