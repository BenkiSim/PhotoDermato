// Mémorise les dossiers choisis (entrant / partagé) d'un lancement à
// l'autre, pour ne pas avoir à les re-sélectionner à chaque ouverture de
// la page. Un FileSystemDirectoryHandle est clonable et peut être stocké
// tel quel dans IndexedDB (contrairement à localStorage). La permission
// d'accès, elle, doit toujours être re-confirmée par l'utilisateur après
// un redémarrage du navigateur — c'est une exigence de sécurité du
// navigateur, pas une limite de cette application.
//
// Script classique (pas de import/export ES, voir naming.js pour le
// pourquoi) : exposé sur window.PD.storage dans le navigateur. Pas de
// variante Node : IndexedDB n'a pas de sens hors navigateur, ce module
// n'est donc pas couvert par les tests unitaires Node.
(function (global) {
  const DB_NAME = "photodermato";
  const STORE_NAME = "handles";
  const MISC_STORE_NAME = "misc";
  const CUSTOM_TAGS_KEY = "customTags";

  function openDb() {
    return new Promise((resolve, reject) => {
      const request = indexedDB.open(DB_NAME, 2);
      request.onupgradeneeded = (event) => {
        const db = request.result;
        if (!db.objectStoreNames.contains(STORE_NAME)) db.createObjectStore(STORE_NAME);
        if (!db.objectStoreNames.contains(MISC_STORE_NAME)) db.createObjectStore(MISC_STORE_NAME);
      };
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
  }

  // Tags ajoutés en texte libre par l'utilisateur (absents de tags.txt) :
  // mémorisés localement dans ce navigateur pour être reproposés aux
  // prochaines sessions, sans jamais être envoyés nulle part. Stockés
  // séparément par catégorie (dermatose / localisation), puisque les deux
  // champs de recherche sont désormais indépendants.
  async function loadCustomTags() {
    const db = await openDb();
    const stored = await new Promise((resolve, reject) => {
      const tx = db.transaction(MISC_STORE_NAME, "readonly");
      const request = tx.objectStore(MISC_STORE_NAME).get(CUSTOM_TAGS_KEY);
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
    db.close();
    // Ancien format (tableau unique) vu lors d'une session précédente :
    // reclassé entièrement en "dermatose" plutôt que perdu.
    if (Array.isArray(stored)) return { dermatose: stored, localisation: [] };
    return stored && typeof stored === "object" ? stored : { dermatose: [], localisation: [] };
  }

  async function saveCustomTags(tags) {
    const db = await openDb();
    await new Promise((resolve, reject) => {
      const tx = db.transaction(MISC_STORE_NAME, "readwrite");
      tx.objectStore(MISC_STORE_NAME).put(tags, CUSTOM_TAGS_KEY);
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
    db.close();
  }

  async function saveHandle(key, handle) {
    const db = await openDb();
    await new Promise((resolve, reject) => {
      const tx = db.transaction(STORE_NAME, "readwrite");
      tx.objectStore(STORE_NAME).put(handle, key);
      tx.oncomplete = () => resolve();
      tx.onerror = () => reject(tx.error);
    });
    db.close();
  }

  async function loadHandle(key) {
    const db = await openDb();
    const handle = await new Promise((resolve, reject) => {
      const tx = db.transaction(STORE_NAME, "readonly");
      const request = tx.objectStore(STORE_NAME).get(key);
      request.onsuccess = () => resolve(request.result ?? null);
      request.onerror = () => reject(request.error);
    });
    db.close();
    return handle;
  }

  global.PD = global.PD || {};
  global.PD.storage = { saveHandle, loadHandle, loadCustomTags, saveCustomTags };
})(typeof window !== "undefined" ? window : globalThis);
