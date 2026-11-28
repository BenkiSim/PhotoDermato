// Port JS de mover.py (sanitize_component / build_folder_name) : garder le
// même format de nom de dossier que la version Tkinter, pour que les
// dossiers créés par la version web et la version de bureau restent
// identiques et interchangeables dans le dossier partagé.
//
// Écrit en script classique (pas de import/export ES) : les imports de
// module ES sont bloqués par Chrome sous file:// (CORS), ce qui casserait
// l'ouverture directe du fichier par double-clic — exactement ce qu'on
// veut éviter. Exposé en CommonJS pour les tests sous Node, ou sur
// window.PD.naming dans le navigateur.
(function (global) {
  const INVALID_FILENAME_CHARS = /[<>:"/\\|?*\x00-\x1f]/g;
  const MULTIPLE_SPACES = /\s+/g;

  function sanitizeComponent(value) {
    if (!value) return "";
    // NFKD décompose les accents en lettre de base + diacritique, qu'on
    // retire ensuite ; tout ce qui reste hors ASCII est abandonné, comme
    // le faisait value.encode("ascii", "ignore") côté Python.
    const normalized = value.normalize("NFKD").replace(/[̀-ͯ]/g, "");
    const asciiOnly = normalized.replace(/[^\x00-\x7f]/g, "");
    const cleaned = asciiOnly.replace(INVALID_FILENAME_CHARS, "");
    return cleaned.replace(MULTIPLE_SPACES, " ").trim();
  }

  function formatDateDDMMYYYY(date) {
    const dd = String(date.getDate()).padStart(2, "0");
    const mm = String(date.getMonth() + 1).padStart(2, "0");
    const yyyy = date.getFullYear();
    return `${dd}-${mm}-${yyyy}`;
  }

  function buildFolderName(ipp, tags, date) {
    const parts = [];
    for (const tag of tags) {
      const cleaned = sanitizeComponent(tag);
      if (cleaned) parts.push(cleaned);
    }
    parts.push(formatDateDDMMYYYY(date));
    if (ipp) {
      const cleanedIpp = sanitizeComponent(ipp);
      if (cleanedIpp) parts.push(cleanedIpp);
    }
    return parts.join("_");
  }

  // Même règle de résolution de collision que mover.py::_unique_destination,
  // mais adaptée à un prédicat d'existence asynchrone (File System Access
  // API) plutôt qu'à Path.exists().
  async function uniqueFileName(fileExists, filename) {
    if (!(await fileExists(filename))) return filename;
    const dotIndex = filename.lastIndexOf(".");
    const stem = dotIndex > 0 ? filename.slice(0, dotIndex) : filename;
    const suffix = dotIndex > 0 ? filename.slice(dotIndex) : "";
    let counter = 1;
    while (true) {
      const candidate = `${stem}_${counter}${suffix}`;
      if (!(await fileExists(candidate))) return candidate;
      counter += 1;
    }
  }

  const api = { sanitizeComponent, buildFolderName, uniqueFileName };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.PD = global.PD || {};
    global.PD.naming = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
