// Logique de l'interface : choix des dossiers, liste des photos
// entrantes, sélection (y compris par rafale), tags catégorisés, lecture
// de code-barre pour l'IPP, et création de session (déplacement vers le
// dossier partagé). Script classique (pas de modules ES, voir naming.js
// pour le pourquoi).
(function () {
  const { naming, exif, storage, fsUtils, tags, burst, barcode } = window.PD;

  // Même convention que config.json côté application de bureau : les
  // sessions sans IPP connu vont dans ce sous-dossier du dossier partagé.
  const UNIDENTIFIED_SUBFOLDER = "_non_identifiees";
  // Le déplacement modifie les deux dossiers (écriture dans le partagé,
  // suppression dans l'entrant) : les deux ont donc besoin de la
  // permission readwrite, pas seulement le dossier partagé.
  const ACCESS_MODE = "readwrite";
  // Même règle que config.json (ipp_regex) : un IPP ne contient que des
  // chiffres, utilisée à la fois pour la validation du champ et pour
  // l'extraction depuis un code-barre lu.
  const IPP_REGEX_SOURCE = "^(\\d+)$";

  // Brave, contrairement à Edge/Chrome, désactive cette API par défaut
  // (choix de confidentialité) : elle reste disponible derrière un
  // réglage caché, d'où ce rappel chaque fois qu'un souci d'accès aux
  // dossiers est détecté.
  const BRAVE_HINT =
    "Avec Brave : ouvrez brave://flags, cherchez « File System Access API », activez-la, puis redémarrez le navigateur.";

  const state = {
    incomingHandle: null,
    sharedHandle: null,
    incomingPendingHandle: null,
    sharedPendingHandle: null,
    photos: [], // { name, fileHandle, file, objectUrl, captureDate, _cardEl, _dateEl }
    selected: new Set(),
    burstCursor: 0,
    tagCategories: {}, // tag -> catégorie (déduite des sections de tags.txt)
    tagOrder: [], // tags dans l'ordre d'apparition (glossaire + tags ajoutés localement)
    categoryColors: {},
    customTags: [],
    selectedTags: [],
  };

  const els = {};

  function cacheEls() {
    [
      "incoming-name",
      "incoming-btn",
      "shared-name",
      "shared-btn",
      "refresh-btn",
      "burst-btn",
      "placeholder",
      "grid",
      "session-bar",
      "selection-count",
      "ipp-input",
      "barcode-btn",
      "tag-chips",
      "tag-search-input",
      "tag-suggestions",
      "date-input",
      "create-session-btn",
      "toast",
    ].forEach((id) => {
      els[id] = document.getElementById(id);
    });
  }

  function pad2(n) {
    return String(n).padStart(2, "0");
  }

  function todayInputValue() {
    const d = new Date();
    return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
  }

  function showToast(message, isError) {
    els.toast.textContent = message;
    els.toast.className = "toast" + (isError ? " error" : "");
    els.toast.hidden = false;
    clearTimeout(showToast._timer);
    showToast._timer = setTimeout(() => {
      els.toast.hidden = true;
    }, 5000);
  }

  async function init() {
    cacheEls();

    if (!fsUtils.supportsFileSystemAccess()) {
      document.body.innerHTML =
        '<div class="unsupported">Ce navigateur ne permet pas l’accès direct aux fichiers ' +
        "nécessaires (File System Access API). Utilisez Microsoft Edge ou Google Chrome.<br><br>" +
        BRAVE_HINT +
        "</div>";
      return;
    }

    await loadTagData();

    els["incoming-btn"].addEventListener("click", () => chooseFolder("incoming"));
    els["shared-btn"].addEventListener("click", () => chooseFolder("shared"));
    els["refresh-btn"].addEventListener("click", refreshList);
    els["burst-btn"].addEventListener("click", findOneBurst);
    els["barcode-btn"].addEventListener("click", onScanBarcode);
    els["create-session-btn"].addEventListener("click", onCreateSession);
    els["date-input"].addEventListener("input", (e) => {
      e.target.dataset.userEdited = "1";
    });
    els["date-input"].value = todayInputValue();

    setupTagField();

    await tryRestoreHandle("incoming");
    await tryRestoreHandle("shared");
    updateFolderUi();
    renderGrid();
  }

  // -- dossiers -------------------------------------------------------

  async function tryRestoreHandle(kind) {
    const handle = await storage.loadHandle(kind);
    if (!handle) return;
    const granted = (await handle.queryPermission({ mode: ACCESS_MODE })) === "granted";
    if (granted) {
      state[kind + "Handle"] = handle;
      if (kind === "incoming") await refreshList();
    } else {
      // La permission doit être redemandée via un geste utilisateur :
      // on garde le handle en mémoire, le bouton "Choisir" redevient un
      // bouton "Reprendre l'accès" qui redemande la permission sur ce
      // même dossier plutôt que d'en faire choisir un nouveau.
      state[kind + "PendingHandle"] = handle;
    }
  }

  async function chooseFolder(kind) {
    try {
      const pending = state[kind + "PendingHandle"];
      if (pending) {
        const granted = await fsUtils.ensurePermission(pending, ACCESS_MODE);
        if (!granted) {
          showToast("Accès refusé au dossier mémorisé.", true);
          return;
        }
        state[kind + "Handle"] = pending;
        state[kind + "PendingHandle"] = null;
      } else {
        const handle = await fsUtils.pickDirectory(ACCESS_MODE);
        if (!handle) return;
        state[kind + "Handle"] = handle;
        await storage.saveHandle(kind, handle);
      }
      updateFolderUi();
      if (kind === "incoming") await refreshList();
    } catch (err) {
      // Cas typique : Brave avec la fonctionnalité désactivée par défaut
      // (voir BRAVE_HINT) — le bouton showDirectoryPicker existe mais
      // l'appel est bloqué/rejeté, plutôt que simplement absent.
      console.error("Échec de l'accès au dossier :", err);
      const detail = (err && err.message) || "erreur inconnue";
      showToast(`Impossible d'accéder au dossier (${detail}). ${BRAVE_HINT}`, true);
    }
  }

  function updateFolderUi() {
    const incomingLabel = state.incomingHandle
      ? state.incomingHandle.name
      : state.incomingPendingHandle
        ? state.incomingPendingHandle.name + " (accès à reprendre)"
        : "non choisi";
    const sharedLabel = state.sharedHandle
      ? state.sharedHandle.name
      : state.sharedPendingHandle
        ? state.sharedPendingHandle.name + " (accès à reprendre)"
        : "non choisi";

    els["incoming-name"].textContent = incomingLabel;
    els["shared-name"].textContent = sharedLabel;
    els["incoming-btn"].textContent = state.incomingPendingHandle ? "Reprendre l'accès" : "Choisir";
    els["shared-btn"].textContent = state.sharedPendingHandle ? "Reprendre l'accès" : "Choisir";
    els["refresh-btn"].disabled = !state.incomingHandle;
    els["session-bar"].hidden = !(state.incomingHandle && state.sharedHandle);
  }

  // -- liste des photos -------------------------------------------------

  async function refreshList() {
    if (!state.incomingHandle) return;
    els["refresh-btn"].disabled = true;
    const previousLabel = els["refresh-btn"].textContent;
    els["refresh-btn"].textContent = "Chargement…";

    for (const photo of state.photos) URL.revokeObjectURL(photo.objectUrl);
    state.photos = [];
    state.selected.clear();
    state.burstCursor = 0;

    const entries = await fsUtils.listImageFileHandles(state.incomingHandle);
    const withFiles = await Promise.all(
      entries.map(async ({ name, fileHandle }) => {
        const file = await fileHandle.getFile();
        return { name, fileHandle, file, objectUrl: URL.createObjectURL(file), captureDate: null };
      }),
    );
    // Ordre d'arrivée approximatif : date de dernière modification du
    // fichier, faute de pouvoir observer l'arrivée réelle sans un
    // processus en tâche de fond (hors de portée du socle minimal).
    withFiles.sort((a, b) => a.file.lastModified - b.file.lastModified);
    state.photos = withFiles;

    renderGrid();
    updateSelectionUi();
    els["burst-btn"].disabled = state.photos.length === 0;

    // La liste s'affiche tout de suite avec les vignettes ; les dates
    // EXIF se complètent ensuite en arrière-plan sans bloquer l'affichage,
    // et le repère de rafale se met à jour au fur et à mesure.
    state.photos.forEach(async (photo) => {
      photo.captureDate = await exif.readCaptureDate(photo.file);
      if (photo._dateEl) photo._dateEl.textContent = formatDateFr(photo.captureDate);
      recomputeBurstHighlighting();
    });

    els["refresh-btn"].disabled = false;
    els["refresh-btn"].textContent = previousLabel;
  }

  function formatDateFr(date) {
    if (!date) return "date inconnue";
    return (
      `${pad2(date.getDate())}/${pad2(date.getMonth() + 1)}/${date.getFullYear()} ` +
      `${pad2(date.getHours())}:${pad2(date.getMinutes())}`
    );
  }

  function renderGrid() {
    if (!state.incomingHandle) {
      els.placeholder.hidden = false;
      els.placeholder.textContent = "Choisissez d'abord le dossier entrant et le dossier partagé ci-dessus.";
      els.grid.hidden = true;
      els.grid.innerHTML = "";
      return;
    }
    if (state.photos.length === 0) {
      els.placeholder.hidden = false;
      els.placeholder.textContent = "Aucune photo trouvée dans le dossier entrant.";
      els.grid.hidden = true;
      els.grid.innerHTML = "";
      return;
    }

    els.placeholder.hidden = true;
    els.grid.hidden = false;
    els.grid.innerHTML = "";

    for (const photo of state.photos) {
      const card = document.createElement("div");
      card.className = "card" + (state.selected.has(photo.name) ? " selected" : "");
      card.dataset.name = photo.name;

      const img = document.createElement("img");
      img.src = photo.objectUrl;
      img.loading = "lazy";
      img.alt = photo.name;

      const meta = document.createElement("div");
      meta.className = "card-meta";
      const nameEl = document.createElement("div");
      nameEl.className = "card-name";
      nameEl.textContent = photo.name;
      const dateEl = document.createElement("div");
      dateEl.className = "card-date";
      dateEl.textContent = formatDateFr(photo.captureDate);

      meta.appendChild(nameEl);
      meta.appendChild(dateEl);
      card.appendChild(img);
      card.appendChild(meta);
      card.addEventListener("click", () => toggleSelect(photo.name));

      photo._cardEl = card;
      photo._dateEl = dateEl;

      els.grid.appendChild(card);
    }

    recomputeBurstHighlighting();
  }

  function toggleSelect(name) {
    if (state.selected.has(name)) {
      state.selected.delete(name);
    } else {
      state.selected.add(name);
    }
    const photo = state.photos.find((p) => p.name === name);
    if (photo && photo._cardEl) photo._cardEl.classList.toggle("selected", state.selected.has(name));
    updateSelectionUi();
  }

  function updateSelectionUi() {
    const count = state.selected.size;
    els["selection-count"].textContent = `${count} photo(s) sélectionnée(s)`;
    els["create-session-btn"].disabled = count === 0;
    els["barcode-btn"].disabled = count === 0;

    if (count > 0 && !els["date-input"].dataset.userEdited) {
      const withDate = state.photos.find((p) => state.selected.has(p.name) && p.captureDate);
      if (withDate) {
        const d = withDate.captureDate;
        els["date-input"].value = `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
      }
    }
  }

  // -- rafales ----------------------------------------------------------

  function recomputeBurstHighlighting() {
    const indexMap = new Map(state.photos.map((p, i) => [p.name, i]));
    const clusters = burst.orderedBursts(state.photos, (name) => indexMap.get(name));
    const membership = new Map();
    clusters.forEach((cluster, idx) => {
      const cls = idx % 2 === 0 ? "burst-a" : "burst-b";
      for (const p of cluster) membership.set(p.name, cls);
    });
    for (const photo of state.photos) {
      if (!photo._cardEl) continue;
      photo._cardEl.classList.remove("burst-a", "burst-b");
      const cls = membership.get(photo.name);
      if (cls) photo._cardEl.classList.add(cls);
    }
  }

  function findOneBurst() {
    if (state.photos.length === 0) return;
    const indexMap = new Map(state.photos.map((p, i) => [p.name, i]));
    const clusters = burst.orderedBursts(state.photos, (name) => indexMap.get(name));
    if (clusters.length === 0) {
      state.burstCursor = 0;
      showToast("Aucune rafale trouvée (aucun groupe de 5 minutes ou moins parmi les photos affichées).", true);
      return;
    }

    const cluster = clusters[state.burstCursor % clusters.length];
    state.burstCursor += 1;

    state.selected.clear();
    for (const p of cluster) state.selected.add(p.name);
    for (const photo of state.photos) {
      if (photo._cardEl) photo._cardEl.classList.toggle("selected", state.selected.has(photo.name));
    }
    updateSelectionUi();

    const d = cluster[0].captureDate;
    const dateLabel = d ? ` (${formatDateFr(d)})` : "";
    showToast(`Rafale sélectionnée : ${cluster.length} photo(s)${dateLabel}.`, false);
  }

  // -- code-barre (IPP) --------------------------------------------------

  async function onScanBarcode() {
    const selectedPhotos = state.photos.filter((p) => state.selected.has(p.name));
    if (selectedPhotos.length === 0) return;

    const btn = els["barcode-btn"];
    btn.disabled = true;
    const previousLabel = btn.textContent;
    btn.textContent = "Lecture…";

    try {
      const files = selectedPhotos.map((p) => p.file);
      const result = await barcode.findIppInFiles(files, IPP_REGEX_SOURCE);
      if (result) {
        els["ipp-input"].value = result.ipp;
        showToast(`IPP ${result.ipp} lu depuis ${result.fromFile}.`, false);
      } else {
        showToast("Aucun code-barre lisible parmi les photos sélectionnées.", true);
      }
    } catch (err) {
      console.error(err);
      showToast("Erreur lors de la lecture du code-barre : " + err.message, true);
    } finally {
      btn.disabled = state.selected.size === 0;
      btn.textContent = previousLabel;
    }
  }

  // -- tags ---------------------------------------------------------------

  async function loadTagData() {
    const { categories, order } = tags.parseTagsWithCategories(window.PD.tagsRawText || "");
    state.tagCategories = categories;
    state.tagOrder = order.slice();
    state.customTags = await storage.loadCustomTags();
    for (const tag of state.customTags) {
      if (!state.tagOrder.includes(tag)) state.tagOrder.push(tag);
    }
    const categoryOrder = state.tagOrder.map((t) => state.tagCategories[t]).filter(Boolean);
    state.categoryColors = tags.assignCategoryColors(categoryOrder);
  }

  function dotColorFor(tag) {
    const category = state.tagCategories[tag];
    if (!category) return "#9a9a94";
    return state.categoryColors[category] || "#9a9a94";
  }

  function matchingTagCandidates(query) {
    const q = query.trim().toLowerCase();
    const candidates = state.tagOrder.filter((t) => !state.selectedTags.includes(t));
    const matches = q ? candidates.filter((t) => t.toLowerCase().includes(q)) : candidates;
    return matches.slice(0, 50);
  }

  function renderTagChips() {
    els["tag-chips"].innerHTML = "";
    for (const tag of state.selectedTags) {
      const chip = document.createElement("span");
      chip.className = "tag-chip";

      const dot = document.createElement("span");
      dot.className = "tag-chip-dot";
      dot.style.background = dotColorFor(tag);

      const label = document.createElement("span");
      label.textContent = tag;

      const removeBtn = document.createElement("button");
      removeBtn.type = "button";
      removeBtn.className = "tag-chip-remove";
      removeBtn.textContent = "×";
      removeBtn.addEventListener("click", () => removeTag(tag));

      chip.appendChild(dot);
      chip.appendChild(label);
      chip.appendChild(removeBtn);
      els["tag-chips"].appendChild(chip);
    }
  }

  function renderTagSuggestions() {
    const matches = matchingTagCandidates(els["tag-search-input"].value);
    const list = els["tag-suggestions"];
    list.innerHTML = "";
    if (matches.length === 0) {
      list.hidden = true;
      return;
    }
    for (const tag of matches) {
      const li = document.createElement("li");
      li.className = "tag-suggestion";

      const dot = document.createElement("span");
      dot.className = "tag-suggestion-dot";
      dot.style.background = dotColorFor(tag);

      const label = document.createElement("span");
      label.textContent = tag;

      const categoryLabel = document.createElement("span");
      categoryLabel.className = "tag-suggestion-category";
      categoryLabel.textContent = state.tagCategories[tag] || "";

      li.appendChild(dot);
      li.appendChild(label);
      li.appendChild(categoryLabel);
      // mousedown (plutôt que click) pour agir avant que le blur de
      // l'input ne masque la liste de suggestions.
      li.addEventListener("mousedown", (e) => {
        e.preventDefault();
        addTag(tag);
      });
      list.appendChild(li);
    }
    list.hidden = false;
  }

  function addTag(rawTag) {
    const trimmed = rawTag.trim();
    els["tag-search-input"].value = "";
    if (!trimmed || state.selectedTags.includes(trimmed)) {
      renderTagSuggestions();
      return;
    }
    state.selectedTags.push(trimmed);
    const isNew = !state.tagOrder.includes(trimmed);
    if (isNew) {
      // Tag libre absent du glossaire : mémorisé localement (ce
      // navigateur uniquement) pour être reproposé aux prochaines
      // sessions, jamais envoyé nulle part.
      state.customTags.push(trimmed);
      state.tagOrder.push(trimmed);
      storage.saveCustomTags(state.customTags).catch((err) => console.error("Échec de sauvegarde du tag :", err));
    }
    renderTagChips();
    renderTagSuggestions();
  }

  function removeTag(tag) {
    state.selectedTags = state.selectedTags.filter((t) => t !== tag);
    renderTagChips();
    renderTagSuggestions();
  }

  function commitPendingTagInput() {
    const text = els["tag-search-input"].value.trim();
    if (!text) return;
    const matches = matchingTagCandidates(text);
    const exact = matches.find((t) => t.toLowerCase() === text.toLowerCase());
    addTag(exact || text);
  }

  function setupTagField() {
    els["tag-search-input"].addEventListener("input", renderTagSuggestions);
    els["tag-search-input"].addEventListener("focus", renderTagSuggestions);
    els["tag-search-input"].addEventListener("blur", () => {
      setTimeout(() => {
        els["tag-suggestions"].hidden = true;
      }, 150);
    });
    els["tag-search-input"].addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        commitPendingTagInput();
      } else if (e.key === "Escape") {
        els["tag-suggestions"].hidden = true;
      }
    });
    renderTagChips();
  }

  // -- création de session ------------------------------------------------

  async function onCreateSession() {
    const selectedPhotos = state.photos.filter((p) => state.selected.has(p.name));
    if (selectedPhotos.length === 0) return;

    const ippRaw = els["ipp-input"].value.trim();
    if (ippRaw && !new RegExp(IPP_REGEX_SOURCE).test(ippRaw)) {
      showToast("L'IPP doit être uniquement numérique (ou laissé vide si inconnu).", true);
      return;
    }
    commitPendingTagInput();
    const sessionTags = state.selectedTags.slice();
    const dateValue = els["date-input"].value;
    const date = dateValue ? new Date(dateValue + "T00:00:00") : new Date();

    const createBtn = els["create-session-btn"];
    createBtn.disabled = true;
    const previousLabel = createBtn.textContent;
    createBtn.textContent = "Déplacement…";

    try {
      const folderName = naming.buildFolderName(ippRaw || null, sessionTags, date);
      let destRoot = state.sharedHandle;
      let finalFolderName = folderName;
      if (!ippRaw) {
        destRoot = await fsUtils.getOrCreateSubdirectory(state.sharedHandle, UNIDENTIFIED_SUBFOLDER);
        const now = new Date();
        finalFolderName = `${folderName}_${pad2(now.getHours())}${pad2(now.getMinutes())}${pad2(now.getSeconds())}`;
      }
      const sessionDir = await fsUtils.getOrCreateSubdirectory(destRoot, finalFolderName);

      let moved = 0;
      const failures = [];
      for (const photo of selectedPhotos) {
        try {
          await fsUtils.moveFileIntoDirectory(state.incomingHandle, photo.fileHandle, sessionDir, photo.name);
          moved += 1;
        } catch (err) {
          console.error("Échec du déplacement de", photo.name, err);
          failures.push(photo.name);
        }
      }

      // On retire de la liste les photos effectivement déplacées ; celles
      // en échec restent affichées et sélectionnées, pour un nouvel essai.
      state.photos = state.photos.filter((p) => !(state.selected.has(p.name) && !failures.includes(p.name)));
      for (const photo of selectedPhotos) {
        if (!failures.includes(photo.name)) {
          URL.revokeObjectURL(photo.objectUrl);
          state.selected.delete(photo.name);
        }
      }
      renderGrid();
      updateSelectionUi();
      els["burst-btn"].disabled = state.photos.length === 0;
      state.burstCursor = 0;

      if (failures.length === 0) {
        showToast(`Session créée : ${finalFolderName} (${moved} photo(s)).`, false);
        els["ipp-input"].value = "";
        state.selectedTags = [];
        renderTagChips();
        renderTagSuggestions();
        delete els["date-input"].dataset.userEdited;
        els["date-input"].value = todayInputValue();
      } else {
        showToast(`${moved} photo(s) déplacée(s), ${failures.length} échec(s) : ${failures.join(", ")}`, true);
      }
    } catch (err) {
      console.error(err);
      showToast("Impossible de créer la session : " + err.message, true);
    } finally {
      createBtn.disabled = state.selected.size === 0;
      createBtn.textContent = previousLabel;
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
