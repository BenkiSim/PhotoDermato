// Accès aux dossiers via la File System Access API (Chrome/Edge) : lire le
// dossier entrant, écrire dans le dossier partagé — tout se passe en
// local, dans le navigateur, sans serveur ni programme à installer.
//
// Script classique (pas de import/export ES, voir naming.js pour le
// pourquoi) : exposé en CommonJS pour les tests sous Node, ou sur
// window.PD.fsUtils dans le navigateur.
(function (global) {
  const namingApi = typeof module !== "undefined" && module.exports ? require("./naming.js") : global.PD.naming;

  const IMAGE_EXTENSIONS = [".jpg", ".jpeg", ".png", ".bmp", ".tiff"];

  function isImageFile(name) {
    const lower = name.toLowerCase();
    return IMAGE_EXTENSIONS.some((ext) => lower.endsWith(ext));
  }

  function supportsFileSystemAccess() {
    return typeof window !== "undefined" && "showDirectoryPicker" in window;
  }

  /**
   * @param {"read"|"readwrite"} mode
   * @returns {Promise<FileSystemDirectoryHandle|null>} null si l'utilisateur annule
   */
  async function pickDirectory(mode) {
    try {
      return await window.showDirectoryPicker({ mode });
    } catch (err) {
      if (err && err.name === "AbortError") return null;
      throw err;
    }
  }

  /**
   * S'assure que la permission d'accès à `handle` est accordée, en la
   * redemandant si besoin (cas d'un handle restauré depuis IndexedDB après
   * un redémarrage du navigateur).
   * @returns {Promise<boolean>}
   */
  async function ensurePermission(handle, mode) {
    if ((await handle.queryPermission({ mode })) === "granted") return true;
    const result = await handle.requestPermission({ mode });
    return result === "granted";
  }

  /**
   * @param {FileSystemDirectoryHandle} dirHandle
   * @returns {Promise<Array<{name: string, fileHandle: FileSystemFileHandle}>>}
   */
  async function listImageFileHandles(dirHandle) {
    const entries = [];
    for await (const entry of dirHandle.values()) {
      if (entry.kind === "file" && isImageFile(entry.name)) {
        entries.push({ name: entry.name, fileHandle: entry });
      }
    }
    return entries;
  }

  async function fileExistsInDir(dirHandle, name) {
    try {
      await dirHandle.getFileHandle(name, { create: false });
      return true;
    } catch (err) {
      if (err && err.name === "NotFoundError") return false;
      throw err;
    }
  }

  /**
   * Déplace (copie + suppression de l'original, la File System Access API
   * n'offrant pas de renommage atomique inter-dossiers) un fichier du
   * dossier entrant vers le dossier partagé, sous le nom souhaité, en
   * résolvant les collisions de nom (a.jpg -> a_1.jpg...) exactement comme
   * mover.py.
   *
   * @param {FileSystemDirectoryHandle} sourceDirHandle
   * @param {FileSystemFileHandle} sourceFileHandle
   * @param {FileSystemDirectoryHandle} destDirHandle
   * @param {string} desiredName nom de fichier souhaité dans la destination (avec extension)
   * @returns {Promise<string>} le nom de fichier final utilisé dans la destination
   */
  async function moveFileIntoDirectory(sourceDirHandle, sourceFileHandle, destDirHandle, desiredName) {
    const finalName = await namingApi.uniqueFileName(
      (name) => fileExistsInDir(destDirHandle, name),
      desiredName,
    );

    const file = await sourceFileHandle.getFile();
    const destFileHandle = await destDirHandle.getFileHandle(finalName, { create: true });
    const writable = await destFileHandle.createWritable();
    await writable.write(file);
    await writable.close();

    await sourceDirHandle.removeEntry(sourceFileHandle.name);
    return finalName;
  }

  /**
   * Crée récursivement les sous-dossiers nécessaires et renvoie le handle
   * du dossier final (équivalent de Path.mkdir(parents=True, exist_ok=True)
   * suivi d'un accès au dossier).
   * @param {FileSystemDirectoryHandle} rootHandle
   * @param {string} folderName nom du dossier de session à créer directement sous rootHandle
   */
  async function getOrCreateSubdirectory(rootHandle, folderName) {
    return rootHandle.getDirectoryHandle(folderName, { create: true });
  }

  const api = {
    IMAGE_EXTENSIONS,
    isImageFile,
    supportsFileSystemAccess,
    pickDirectory,
    ensurePermission,
    listImageFileHandles,
    moveFileIntoDirectory,
    getOrCreateSubdirectory,
  };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  } else {
    global.PD = global.PD || {};
    global.PD.fsUtils = api;
  }
})(typeof window !== "undefined" ? window : globalThis);
