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

  function openDb() {
    return new Promise((resolve, reject) => {
      const request = indexedDB.open(DB_NAME, 1);
      request.onupgradeneeded = () => {
        request.result.createObjectStore(STORE_NAME);
      };
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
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
  global.PD.storage = { saveHandle, loadHandle };
})(typeof window !== "undefined" ? window : globalThis);
