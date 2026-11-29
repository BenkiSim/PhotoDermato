// Lecture minimale de la date de prise de vue EXIF à partir des octets
// bruts d'un JPEG, sans aucune dépendance externe (on reste 100% local et
// sans étape de build). Même ordre de priorité que exif_utils.py côté
// Python : DateTimeOriginal, puis DateTimeDigitized, puis DateTime
// (IFD0) ; renvoie null si aucune des trois n'est présente/lisible.
//
// Script classique (pas de import/export ES, voir naming.js pour le
// pourquoi) : exposé en CommonJS pour les tests sous Node, ou sur
// window.PD.exif dans le navigateur.
(function (global) {
  const TAG_DATETIME = 0x0132;
  const TAG_EXIF_IFD_POINTER = 0x8769;
  const TAG_DATETIME_ORIGINAL = 0x9003;
  const TAG_DATETIME_DIGITIZED = 0x9004;

  // Suffisant pour couvrir les marqueurs JPEG précédant les données image
  // et la totalité d'un segment APP1/EXIF (limité à 64 Ko par le format
  // JPEG).
  const HEADER_BYTES_TO_READ = 128 * 1024;

  function parseExifDateString(str) {
    const m = /^(\d{4}):(\d{2}):(\d{2}) (\d{2}):(\d{2}):(\d{2})/.exec(str);
    if (!m) return null;
    const [, y, mo, d, h, mi, s] = m;
    const date = new Date(Number(y), Number(mo) - 1, Number(d), Number(h), Number(mi), Number(s));
    return Number.isNaN(date.getTime()) ? null : date;
  }

  function readIfdEntries(view, tiffStart, ifdOffset, littleEndian) {
    const entries = new Map();
    const count = view.getUint16(tiffStart + ifdOffset, littleEndian);
    for (let i = 0; i < count; i++) {
      const entryOffset = tiffStart + ifdOffset + 2 + i * 12;
      const tag = view.getUint16(entryOffset, littleEndian);
      const numValues = view.getUint32(entryOffset + 4, littleEndian);
      const valueOffsetField = entryOffset + 8;
      entries.set(tag, { numValues, valueOffsetField });
    }
    return entries;
  }

  function readAsciiValue(view, tiffStart, entry, littleEndian) {
    const { numValues, valueOffsetField } = entry;
    // Une valeur ASCII qui tient sur 4 octets ou moins est stockée
    // directement dans le champ ; sinon ce champ contient un offset vers
    // la donnée réelle (règle générale du format TIFF).
    const dataOffset =
      numValues <= 4 ? valueOffsetField : tiffStart + view.getUint32(valueOffsetField, littleEndian);
    const bytes = new Uint8Array(view.buffer, view.byteOffset + dataOffset, numValues);
    let str = "";
    for (let i = 0; i < bytes.length && bytes[i] !== 0; i++) {
      str += String.fromCharCode(bytes[i]);
    }
    return str;
  }

  function findExifTiffStart(view) {
    if (view.getUint16(0) !== 0xffd8) return null; // pas un JPEG (pas de marqueur SOI)
    let offset = 2;
    while (offset < view.byteLength - 4) {
      const marker = view.getUint16(offset);
      if ((marker & 0xff00) !== 0xff00) break;
      if (marker === 0xffda) break; // SOS : début des données image, pas d'EXIF trouvé avant
      const segmentLength = view.getUint16(offset + 2);
      if (marker === 0xffe1) {
        const exifHeader = String.fromCharCode(
          view.getUint8(offset + 4),
          view.getUint8(offset + 5),
          view.getUint8(offset + 6),
          view.getUint8(offset + 7),
        );
        if (exifHeader === "Exif") return offset + 10;
      }
      offset += 2 + segmentLength;
    }
    return null;
  }

  /**
   * @param {File} file
   * @returns {Promise<Date|null>}
   */
  async function readCaptureDate(file) {
    try {
      const headBuffer = await file.slice(0, HEADER_BYTES_TO_READ).arrayBuffer();
      const view = new DataView(headBuffer);
      const tiffStart = findExifTiffStart(view);
      if (tiffStart === null) return null;

      const byteOrderMark = String.fromCharCode(view.getUint8(tiffStart), view.getUint8(tiffStart + 1));
      const littleEndian = byteOrderMark === "II";
      const ifd0Offset = view.getUint32(tiffStart + 4, littleEndian);
      const ifd0 = readIfdEntries(view, tiffStart, ifd0Offset, littleEndian);

      let exifIfd = new Map();
      if (ifd0.has(TAG_EXIF_IFD_POINTER)) {
        const pointerEntry = ifd0.get(TAG_EXIF_IFD_POINTER);
        const exifIfdOffset = view.getUint32(pointerEntry.valueOffsetField, littleEndian);
        exifIfd = readIfdEntries(view, tiffStart, exifIfdOffset, littleEndian);
      }

      for (const tag of [TAG_DATETIME_ORIGINAL, TAG_DATETIME_DIGITIZED]) {
        if (exifIfd.has(tag)) {
          const date = parseExifDateString(readAsciiValue(view, tiffStart, exifIfd.get(tag), littleEndian));
          if (date) return date;
        }
      }
      if (ifd0.has(TAG_DATETIME)) {
        const date = parseExifDateString(readAsciiValue(view, tiffStart, ifd0.get(TAG_DATETIME), littleEndian));
        if (date) return date;
      }
      return null;
    } catch (err) {
      console.warn("Lecture EXIF impossible pour", file.name, err);
      return null;
    }
  }

  const api = { readCaptureDate };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.PD = global.PD || {};
    global.PD.exif = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
