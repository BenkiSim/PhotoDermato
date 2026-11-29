// Logique de l'interface : choix des dossiers, liste des photos
// entrantes, sélection (y compris par rafale), tags catégorisés
// (dermatose / localisation), lecture de code-barre pour l'IPP, et
// création de session (déplacement vers le dossier partagé). Script
// classique (pas de modules ES, voir naming.js pour le pourquoi).
(function () {
  const { naming, exif, storage, fsUtils, tags, burst, barcode } = window.PD;

  const TAG_KINDS = ["dermatose", "localisation"];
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

  const MONTHS_FR = [
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
  ];

  const state = {
    incomingHandle: null,
    sharedHandle: null,
    incomingPendingHandle: null,
    sharedPendingHandle: null,
    photos: [], // { name, fileHandle, file, objectUrl, captureDate, _cardEl, _dateEl }
    selected: new Set(),
    burstCursor: 0,
    tagCategories: {}, // tag -> catégorie (déduite des sections de tags.txt)
    tagPools: { dermatose: [], localisation: [] }, // candidats de recherche par champ
    categoryColors: {},
    customTags: { dermatose: [], localisation: [] },
    selectedTags: { dermatose: [], localisation: [] },
    lastSessionDir: null,
    lastSessionLabel: "",
    viewerObjectUrls: [],
  };

  const els = {};

  function cacheEls() {
    [
      "incoming-name",
      "incoming-btn",
      "shared-name",
      "shared-btn",
      "open-shared-btn",
      "refresh-btn",
      "burst-btn",
      "placeholder",
      "grid",
      "session-bar",
      "selection-count",
      "ipp-input",
      "barcode-btn",
      "tag-chips-dermatose",
      "tag-search-input-dermatose",
      "tag-suggestions-dermatose",
      "tag-chips-localisation",
      "tag-search-input-localisation",
      "tag-suggestions-localisation",
      "date-input",
      "open-last-session-btn",
      "create-session-btn",
      "toast",
      "folder-viewer",
      "folder-viewer-title",
      "folder-viewer-close",
      "folder-viewer-list",
      "progress-bar",
      "progress-bar-fill",
      "progress-bar-label",
      "image-lightbox",
      "lightbox-title",
      "lightbox-img",
      "lightbox-close",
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
    els["open-shared-btn"].addEventListener("click", () => {
      if (state.sharedHandle) openFolderViewer(state.sharedHandle, "Dossier partagé : " + state.sharedHandle.name);
    });
    els["open-last-session-btn"].addEventListener("click", () => {
      if (state.lastSessionDir) openFolderViewer(state.lastSessionDir, "Session : " + state.lastSessionLabel);
    });
    els["folder-viewer-close"].addEventListener("click", closeFolderViewer);
    els["folder-viewer"].addEventListener("click", (e) => {
      if (e.target === els["folder-viewer"]) closeFolderViewer();
    });
    els["lightbox-close"].addEventListener("click", closeImageLightbox);
    els["image-lightbox"].addEventListener("click", (e) => {
      if (e.target === els["image-lightbox"]) closeImageLightbox();
    });
    document.addEventListener("keydown", onGlobalKeydown);
    els["refresh-btn"].addEventListener("click", refreshList);
    els["burst-btn"].addEventListener("click", findOneBurst);
    els["barcode-btn"].addEventListener("click", onScanBarcode);
    els["create-session-btn"].addEventListener("click", onCreateSession);
    els["date-input"].addEventListener("input", (e) => {
      e.target.dataset.userEdited = "1";
    });
    els["date-input"].value = todayInputValue();

    TAG_KINDS.forEach(setupTagField);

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
    els["open-shared-btn"].disabled = !state.sharedHandle;
    els["refresh-btn"].disabled = !state.incomingHandle;
    els["session-bar"].hidden = !(state.incomingHandle && state.sharedHandle);
  }

  // -- visionneuse de dossier (lecture seule) ----------------------------
  // La File System Access API ne permet pas à une page web d'ouvrir le
  // gestionnaire de fichiers natif (Explorateur/Finder) : les handles
  // qu'elle expose ne révèlent jamais le chemin réel sur le disque, par
  // conception, pour des raisons de confidentialité du navigateur. Cette
  // visionneuse intégrée est l'équivalent pratique le plus proche : elle
  // affiche le contenu du dossier directement dans la page.

  function clearViewerObjectUrls() {
    for (const url of state.viewerObjectUrls) URL.revokeObjectURL(url);
    state.viewerObjectUrls = [];
  }

  function closeFolderViewer() {
    els["folder-viewer"].hidden = true;
    clearViewerObjectUrls();
  }

  async function openFolderViewer(dirHandle, title) {
    els["folder-viewer-title"].textContent = title;
    const listEl = els["folder-viewer-list"];
    clearViewerObjectUrls();
    listEl.innerHTML = "";
    els["folder-viewer"].hidden = false;

    let entries;
    try {
      entries = [];
      for await (const entry of dirHandle.values()) entries.push(entry);
    } catch (err) {
      const p = document.createElement("p");
      p.textContent = "Impossible de lire ce dossier : " + err.message;
      listEl.appendChild(p);
      return;
    }
    entries.sort((a, b) => a.name.localeCompare(b.name));

    if (entries.length === 0) {
      const p = document.createElement("p");
      p.className = "folder-viewer-empty";
      p.textContent = "Dossier vide.";
      listEl.appendChild(p);
      return;
    }

    for (const entry of entries) {
      const row = document.createElement("div");
      row.className = "folder-viewer-row";
      if (entry.kind === "directory") {
        row.classList.add("is-directory");
        row.textContent = entry.name;
      } else if (fsUtils.isImageFile(entry.name)) {
        try {
          const file = await entry.getFile();
          const url = URL.createObjectURL(file);
          state.viewerObjectUrls.push(url);
          const img = document.createElement("img");
          img.src = url;
          img.alt = entry.name;
          const label = document.createElement("span");
          label.textContent = entry.name;
          row.appendChild(img);
          row.appendChild(label);
        } catch (err) {
          row.textContent = entry.name;
        }
      } else {
        row.textContent = entry.name;
      }
      listEl.appendChild(row);
    }
  }

  // -- agrandissement d'une photo (lecture seule) ------------------------

  function openImageLightbox(photo) {
    els["lightbox-title"].textContent = photo.name;
    els["lightbox-img"].src = photo.objectUrl;
    els["lightbox-img"].alt = photo.name;
    els["image-lightbox"].hidden = false;
  }

  function closeImageLightbox() {
    els["image-lightbox"].hidden = true;
  }

  // -- raccourcis clavier -------------------------------------------------
  // Entrée est contextuelle, comme dans l'application de bureau : rien de
  // sélectionné -> cherche une rafale ; une sélection en place -> crée la
  // session. Permet d'enchaîner rafale puis session au clavier (Entrée,
  // Entrée...) sans toucher la souris. Échap ferme la fenêtre ouverte
  // (visionneuse de dossier ou agrandissement de photo).

  function onGlobalKeydown(e) {
    if (e.key === "Escape") {
      if (!els["image-lightbox"].hidden) closeImageLightbox();
      else if (!els["folder-viewer"].hidden) closeFolderViewer();
      return;
    }
    if (e.key !== "Enter") return;
    if (!els["image-lightbox"].hidden || !els["folder-viewer"].hidden) return;
    const active = document.activeElement;
    if (active === els["tag-search-input-dermatose"] || active === els["tag-search-input-localisation"]) {
      // Ces champs gèrent déjà Entrée eux-mêmes (ajout du tag en cours de saisie).
      return;
    }
    e.preventDefault();
    if (state.selected.size === 0) {
      findOneBurst();
    } else if (!els["create-session-btn"].disabled) {
      onCreateSession();
    }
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

    // La liste s'affiche tout de suite avec les vignettes (regroupées par
    // jour d'après la date de modification du fichier) ; les dates EXIF se
    // complètent ensuite en arrière-plan sans bloquer l'affichage. Une
    // photo peut alors changer de groupe de jour une fois sa vraie date de
    // prise de vue connue : le réaffichage est donc groupé (via un délai
    // court) plutôt que refait à chaque photo individuellement.
    const total = state.photos.length;
    let done = 0;
    if (total > 0) {
      els["progress-bar"].hidden = false;
      updateProgressBar(0, total);
    }
    state.photos.forEach(async (photo) => {
      photo.captureDate = await exif.readCaptureDate(photo.file);
      done += 1;
      updateProgressBar(done, total);
      scheduleRegroup();
      if (done === total) els["progress-bar"].hidden = true;
    });

    els["refresh-btn"].disabled = false;
    els["refresh-btn"].textContent = previousLabel;
  }

  function updateProgressBar(done, total) {
    const pct = total > 0 ? Math.round((done / total) * 100) : 0;
    els["progress-bar-fill"].style.width = pct + "%";
    els["progress-bar-label"].textContent = `Chargement des dates : ${done} / ${total}`;
  }

  let _regroupTimer = null;
  function scheduleRegroup() {
    clearTimeout(_regroupTimer);
    _regroupTimer = setTimeout(renderGrid, 200);
  }

  function formatDateFr(date) {
    if (!date) return "date inconnue";
    return (
      `${pad2(date.getDate())}/${pad2(date.getMonth() + 1)}/${date.getFullYear()} ` +
      `${pad2(date.getHours())}:${pad2(date.getMinutes())}`
    );
  }

  // Date utilisée pour grouper/trier une photo : la date de prise de vue
  // (EXIF) une fois connue, sinon la date de modification du fichier en
  // attendant (toujours disponible immédiatement, contrairement à l'EXIF
  // qui se lit en arrière-plan).
  function effectiveDateFor(photo) {
    return photo.captureDate || new Date(photo.file.lastModified);
  }

  function dayKeyFor(photo) {
    const d = effectiveDateFor(photo);
    return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
  }

  function dayLabelFor(photo) {
    const d = effectiveDateFor(photo);
    return `${d.getDate()} ${MONTHS_FR[d.getMonth()]} ${d.getFullYear()}`;
  }

  // Groupes du plus récent au plus ancien (comme l'application de bureau),
  // photos triées chronologiquement à l'intérieur d'un même jour.
  function groupPhotosByDay(photos) {
    const groups = new Map();
    for (const photo of photos) {
      const key = dayKeyFor(photo);
      if (!groups.has(key)) groups.set(key, { label: dayLabelFor(photo), photos: [] });
      groups.get(key).photos.push(photo);
    }
    const orderedKeys = Array.from(groups.keys()).sort((a, b) => (a < b ? 1 : a > b ? -1 : 0));
    return orderedKeys.map((key) => {
      const group = groups.get(key);
      group.photos.sort((a, b) => effectiveDateFor(a) - effectiveDateFor(b));
      return group;
    });
  }

  function buildCard(photo) {
    const card = document.createElement("div");
    card.className = "card" + (state.selected.has(photo.name) ? " selected" : "");
    card.dataset.name = photo.name;

    const imageWrap = document.createElement("div");
    imageWrap.className = "card-image-wrap";

    const img = document.createElement("img");
    img.src = photo.objectUrl;
    img.loading = "lazy";
    img.alt = photo.name;

    const zoomBtn = document.createElement("button");
    zoomBtn.type = "button";
    zoomBtn.className = "card-zoom-btn";
    zoomBtn.textContent = "Zoom";
    zoomBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      openImageLightbox(photo);
    });

    imageWrap.appendChild(img);
    imageWrap.appendChild(zoomBtn);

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
    card.appendChild(imageWrap);
    card.appendChild(meta);
    card.addEventListener("click", () => toggleSelect(photo.name));

    photo._cardEl = card;
    photo._dateEl = dateEl;

    return card;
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

    for (const group of groupPhotosByDay(state.photos)) {
      const header = document.createElement("div");
      header.className = "day-header";
      header.textContent = `${group.label} (${group.photos.length} photo(s))`;
      els.grid.appendChild(header);

      const dayGrid = document.createElement("div");
      dayGrid.className = "day-grid";
      for (const photo of group.photos) dayGrid.appendChild(buildCard(photo));
      els.grid.appendChild(dayGrid);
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

  // Ordre réellement affiché (groupé par jour, jour le plus récent en
  // premier, chronologique à l'intérieur d'un jour) : différent de l'ordre
  // brut de state.photos (trié par date de modification de fichier,
  // toutes photos confondues). "Trouver une rafale" doit proposer le
  // groupe qui apparaît en premier à l'écran, donc son indexation doit
  // suivre cet ordre d'affichage, pas l'ordre brut.
  function renderedOrder() {
    const flat = [];
    for (const group of groupPhotosByDay(state.photos)) flat.push(...group.photos);
    return flat;
  }

  function recomputeBurstHighlighting() {
    const indexMap = new Map(renderedOrder().map((p, i) => [p.name, i]));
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
    const indexMap = new Map(renderedOrder().map((p, i) => [p.name, i]));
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

  // -- tags (dermatose / localisation) -------------------------------------

  async function loadTagData() {
    const { categories, order } = tags.parseTagsWithCategories(window.PD.tagsRawText || "");
    state.tagCategories = categories;
    state.customTags = await storage.loadCustomTags();

    const localisationOrder = order.filter((t) => categories[t] === "Localisations");
    const dermatoseOrder = order.filter((t) => categories[t] !== "Localisations");
    state.tagPools = {
      dermatose: dermatoseOrder.concat(state.customTags.dermatose.filter((t) => !dermatoseOrder.includes(t))),
      localisation: localisationOrder.concat(
        state.customTags.localisation.filter((t) => !localisationOrder.includes(t)),
      ),
    };

    const categoryOrder = order.map((t) => categories[t]).filter(Boolean);
    state.categoryColors = tags.assignCategoryColors(categoryOrder);
  }

  function dotColorFor(tag) {
    const category = state.tagCategories[tag];
    if (!category) return "#9a9a94";
    return state.categoryColors[category] || "#9a9a94";
  }

  function matchingTagCandidates(kind, query) {
    const q = query.trim().toLowerCase();
    const selected = state.selectedTags[kind];
    const candidates = state.tagPools[kind].filter((t) => !selected.includes(t));
    const matches = q ? candidates.filter((t) => t.toLowerCase().includes(q)) : candidates;
    return matches.slice(0, 50);
  }

  function renderTagChips(kind) {
    const container = els[`tag-chips-${kind}`];
    container.innerHTML = "";
    for (const tag of state.selectedTags[kind]) {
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
      removeBtn.addEventListener("click", () => removeTag(kind, tag));

      chip.appendChild(dot);
      chip.appendChild(label);
      chip.appendChild(removeBtn);
      container.appendChild(chip);
    }
  }

  function renderTagSuggestions(kind) {
    const inputEl = els[`tag-search-input-${kind}`];
    const listEl = els[`tag-suggestions-${kind}`];
    const matches = matchingTagCandidates(kind, inputEl.value);
    listEl.innerHTML = "";
    if (matches.length === 0) {
      listEl.hidden = true;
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

      li.appendChild(dot);
      li.appendChild(label);
      // mousedown (plutôt que click) pour agir avant que le blur de
      // l'input ne masque la liste de suggestions.
      li.addEventListener("mousedown", (e) => {
        e.preventDefault();
        addTag(kind, tag);
      });
      listEl.appendChild(li);
    }
    listEl.hidden = false;
  }

  function addTag(kind, rawTag) {
    const trimmed = rawTag.trim();
    els[`tag-search-input-${kind}`].value = "";
    // Fermeture systématique après un ajout (clic ou Entrée) : l'utilisateur
    // relance une recherche volontairement plutôt que de se retrouver avec
    // la liste complète ré-affichée aussitôt.
    els[`tag-suggestions-${kind}`].hidden = true;
    if (!trimmed || state.selectedTags[kind].includes(trimmed)) return;

    state.selectedTags[kind].push(trimmed);
    const isNew = !state.tagPools[kind].includes(trimmed);
    if (isNew) {
      // Tag libre absent du glossaire : mémorisé localement (ce
      // navigateur uniquement) pour être reproposé aux prochaines
      // sessions, jamais envoyé nulle part.
      state.customTags[kind].push(trimmed);
      state.tagPools[kind].push(trimmed);
      storage.saveCustomTags(state.customTags).catch((err) => console.error("Échec de sauvegarde du tag :", err));
    }
    renderTagChips(kind);
  }

  function removeTag(kind, tag) {
    state.selectedTags[kind] = state.selectedTags[kind].filter((t) => t !== tag);
    renderTagChips(kind);
  }

  function commitPendingTagInput(kind) {
    const text = els[`tag-search-input-${kind}`].value.trim();
    if (!text) return;
    const matches = matchingTagCandidates(kind, text);
    const exact = matches.find((t) => t.toLowerCase() === text.toLowerCase());
    addTag(kind, exact || text);
  }

  function setupTagField(kind) {
    const inputEl = els[`tag-search-input-${kind}`];
    const listEl = els[`tag-suggestions-${kind}`];
    inputEl.addEventListener("input", () => renderTagSuggestions(kind));
    inputEl.addEventListener("focus", () => renderTagSuggestions(kind));
    inputEl.addEventListener("blur", () => {
      setTimeout(() => {
        listEl.hidden = true;
      }, 150);
    });
    inputEl.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        commitPendingTagInput(kind);
      } else if (e.key === "Escape") {
        listEl.hidden = true;
      }
    });
    renderTagChips(kind);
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
    TAG_KINDS.forEach(commitPendingTagInput);
    const sessionTags = [...state.selectedTags.dermatose, ...state.selectedTags.localisation];
    const dateValue = els["date-input"].value;
    const date = dateValue ? new Date(dateValue + "T00:00:00") : new Date();

    const createBtn = els["create-session-btn"];
    createBtn.disabled = true;
    const previousLabel = createBtn.textContent;
    createBtn.textContent = "Déplacement…";

    try {
      const folderName = naming.buildFolderName(ippRaw || null, sessionTags, date);
      // Pas de sous-dossier dédié aux patients non identifiés : chaque
      // session garde son propre dossier, directement dans le dossier
      // partagé, juste marqué "non identifiee" en fin de nom. Deux
      // sessions sans IPP mais de même type (mêmes tags, même date)
      // partagent naturellement le même dossier plutôt que d'être
      // dispersées sous des noms uniques.
      const finalFolderName = ippRaw ? folderName : `${folderName}_non identifiee`;
      const sessionDir = await fsUtils.getOrCreateSubdirectory(state.sharedHandle, finalFolderName);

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
        state.lastSessionDir = sessionDir;
        state.lastSessionLabel = finalFolderName;
        els["open-last-session-btn"].disabled = false;

        showToast(`Session créée : ${finalFolderName} (${moved} photo(s)).`, false);
        els["ipp-input"].value = "";
        state.selectedTags = { dermatose: [], localisation: [] };
        TAG_KINDS.forEach(renderTagChips);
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
