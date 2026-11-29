// Test de bout en bout du socle minimal, en simulant la File System
// Access API (indisponible en mode headless/CI) avec un petit système de
// fichiers en mémoire. Vérifie le vrai scénario : choix des dossiers,
// affichage de la liste, sélection, création de session, déplacement
// effectif des fichiers (avec résolution de collision de nom), et mise à
// jour de l'IHM en conséquence.
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

const PAGE_URL = "file://" + path.resolve(__dirname, "..", "index.html");

async function main() {
  const browser = await chromium.launch({
    executablePath: "/opt/pw-browsers/chromium",
    headless: true,
    args: ["--no-sandbox"],
  });
  const page = await browser.newPage();

  const consoleErrors = [];
  page.on("pageerror", (e) => consoleErrors.push("pageerror: " + e.message));
  page.on("console", (msg) => {
    if (msg.type() === "error") consoleErrors.push("console: " + msg.text());
  });

  await page.goto(PAGE_URL);

  // Les photos de test (vraies images JPEG, une avec EXIF DateTimeOriginal,
  // une sans) générées précédemment pour les tests du parseur EXIF.
  const exifBytes = fs.readFileSync("/tmp/test_exif.jpg").toString("base64");
  const noExifBytes = fs.readFileSync("/tmp/test_no_exif.jpg").toString("base64");

  // Avant tout clic : neutralise la persistance IndexedDB (les handles
  // simulés ci-dessous sont de simples objets avec méthodes, non
  // clonables par structured clone, donc non stockables comme le
  // seraient de vrais FileSystemHandle) et installe la fausse API.
  await page.evaluate(
    ({ exifB64, noExifB64 }) => {
      window.PD.storage.saveHandle = async () => {};
      window.PD.storage.loadHandle = async () => null;

      function b64ToFile(b64, name) {
        const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
        return new File([bytes], name, { type: "image/jpeg", lastModified: Date.now() });
      }

      function makeDirHandle(name) {
        const children = new Map(); // name -> {kind:'file', file} | {kind:'dir', handle}
        const handle = {
          name,
          kind: "directory",
          async queryPermission() {
            return "granted";
          },
          async requestPermission() {
            return "granted";
          },
          async *values() {
            for (const [childName, entry] of children) {
              if (entry.kind === "file") {
                yield makeFileHandle(childName, entry.file);
              } else {
                yield entry.handle;
              }
            }
          },
          async getFileHandle(childName, opts) {
            const entry = children.get(childName);
            if (entry && entry.kind === "file") return makeFileHandle(childName, entry.file);
            if (!opts || !opts.create) {
              const err = new Error("not found: " + childName);
              err.name = "NotFoundError";
              throw err;
            }
            const empty = new File([], childName);
            children.set(childName, { kind: "file", file: empty });
            return makeFileHandle(childName, empty);
          },
          async getDirectoryHandle(childName, opts) {
            const entry = children.get(childName);
            if (entry && entry.kind === "dir") return entry.handle;
            if (!opts || !opts.create) {
              const err = new Error("not found: " + childName);
              err.name = "NotFoundError";
              throw err;
            }
            const sub = makeDirHandle(childName);
            children.set(childName, { kind: "dir", handle: sub });
            return sub;
          },
          async removeEntry(childName) {
            if (!children.has(childName)) {
              const err = new Error("not found: " + childName);
              err.name = "NotFoundError";
              throw err;
            }
            children.delete(childName);
          },
          // Aides réservées au test (pas partie de la vraie API) pour
          // peupler/inspecter l'arborescence simulée.
          __addFile(childName, file) {
            children.set(childName, { kind: "file", file });
          },
          __listNames() {
            return Array.from(children.keys());
          },
          __getDir(childName) {
            const entry = children.get(childName);
            return entry && entry.kind === "dir" ? entry.handle : null;
          },
        };
        return handle;

        function makeFileHandle(fileName, file) {
          return {
            name: fileName,
            kind: "file",
            async getFile() {
              return file;
            },
            async createWritable() {
              let buffered = null;
              return {
                async write(data) {
                  buffered = data;
                },
                async close() {
                  const newFile =
                    buffered instanceof File || buffered instanceof Blob
                      ? new File([buffered], fileName, { type: "image/jpeg" })
                      : new File([], fileName);
                  children.set(fileName, { kind: "file", file: newFile });
                },
              };
            },
          };
        }
      }

      const incomingRoot = makeDirHandle("incoming-mock");
      incomingRoot.__addFile("a_exif.jpg", b64ToFile(exifB64, "a_exif.jpg"));
      incomingRoot.__addFile("b_no_exif.jpg", b64ToFile(noExifB64, "b_no_exif.jpg"));

      const sharedRoot = makeDirHandle("partage-mock");

      window.__mockIncomingRoot = incomingRoot;
      window.__mockSharedRoot = sharedRoot;
      const pickQueue = [incomingRoot, sharedRoot];
      window.showDirectoryPicker = async () => pickQueue.shift();
    },
    { exifB64: exifBytes, noExifB64: noExifBytes },
  );

  await page.click("#incoming-btn");
  await page.click("#shared-btn");

  await page.waitForSelector("#grid .card", { timeout: 5000 });
  const cardCountAfterList = await page.locator("#grid .card").count();
  assertEqual(cardCountAfterList, 2, "2 cartes affichées après choix des dossiers");

  // Attend que la date EXIF de la première photo soit résolue en arrière-plan.
  await page.waitForFunction(
    () => {
      const el = document.querySelector('.card[data-name="a_exif.jpg"] .card-date');
      return el && el.textContent !== "date inconnue";
    },
    { timeout: 5000 },
  );
  const dateText = await page.textContent('.card[data-name="a_exif.jpg"] .card-date');
  assertEqual(dateText, "06/07/2026 14:30", "date EXIF affichée pour a_exif.jpg");
  const noDateText = await page.textContent('.card[data-name="b_no_exif.jpg"] .card-date');
  assertEqual(noDateText, "date inconnue", "pas de date pour b_no_exif.jpg");

  // Sélectionne la photo avec EXIF, vérifie que le champ date se préremplit.
  await page.click('.card[data-name="a_exif.jpg"]');
  const isSelected = await page.evaluate(
    () => document.querySelector('.card[data-name="a_exif.jpg"]').classList.contains("selected"),
  );
  assertEqual(isSelected, true, "la carte cliquée devient sélectionnée");
  const prefilledDate = await page.inputValue("#date-input");
  assertEqual(prefilledDate, "2026-07-06", "date préremplie depuis l'EXIF de la photo sélectionnée");

  // Reclique : doit se désélectionner (comportement demandé explicitement).
  await page.click('.card[data-name="a_exif.jpg"]');
  const isDeselected = await page.evaluate(
    () => !document.querySelector('.card[data-name="a_exif.jpg"]').classList.contains("selected"),
  );
  assertEqual(isDeselected, true, "un second clic désélectionne la photo");

  // Sélectionne les deux photos pour la création de session.
  await page.click('.card[data-name="a_exif.jpg"]');
  await page.click('.card[data-name="b_no_exif.jpg"]');
  await page.fill("#ipp-input", "123456");

  // Tag de dermatose ajouté par clic sur une suggestion du glossaire : la
  // recherche "Zona" remonte aussi "Varicelle zona virus" (sous-chaîne),
  // on cible donc précisément la suggestion dont le libellé est "Zona".
  await page.fill("#tag-search-input-dermatose", "Zona");
  await page.waitForSelector("#tag-suggestions-dermatose .tag-suggestion");
  const zonaLabel = page.locator("#tag-suggestions-dermatose .tag-suggestion span", { hasText: /^Zona$/ });
  assertEqual(await zonaLabel.count(), 1, "une suggestion dont le libellé exact est « Zona »");
  await zonaLabel.click();
  assertEqual(await page.locator("#tag-chips-dermatose .tag-chip").count(), 1, "la puce « Zona » apparaît après le clic");
  assertEqual(
    await page.isHidden("#tag-suggestions-dermatose"),
    true,
    "le menu de suggestions se referme après un clic sur un tag",
  );

  // Tag de localisation ajouté par Entrée (correspondance exacte avec le glossaire).
  await page.fill("#tag-search-input-localisation", "Avant-bras");
  await page.keyboard.press("Enter");
  assertEqual(
    await page.locator("#tag-chips-localisation .tag-chip").count(),
    1,
    "la puce « Avant-bras » s'ajoute côté localisation",
  );
  assertEqual(
    await page.isHidden("#tag-suggestions-localisation"),
    true,
    "le menu de suggestions se referme aussi après Entrée",
  );

  // Une puce retirée disparaît bien (testée puis réajoutée pour la suite).
  await page.click('#tag-chips-localisation .tag-chip:has-text("Avant-bras") .tag-chip-remove');
  assertEqual(await page.locator("#tag-chips-localisation .tag-chip").count(), 0, "la puce retirée disparaît");
  await page.fill("#tag-search-input-localisation", "Avant-bras");
  await page.keyboard.press("Enter");

  await page.fill("#date-input", "2026-07-06");
  await page.click("#create-session-btn");

  await page.waitForFunction(() => document.querySelectorAll("#grid .card").length === 0, { timeout: 5000 });

  const expectedFolderName = "Zona_Avant-bras_06-07-2026_123456";
  const sharedDirNames = await page.evaluate(() => window.__mockSharedRoot.__listNames());
  assertEqual(sharedDirNames.includes(expectedFolderName), true, "dossier de session créé avec le bon nom");

  const sessionFiles = await page.evaluate((folderName) => {
    const dir = window.__mockSharedRoot.__getDir(folderName);
    return dir.__listNames().sort();
  }, expectedFolderName);
  assertEqual(JSON.stringify(sessionFiles), JSON.stringify(["a_exif.jpg", "b_no_exif.jpg"]), "les deux photos sont dans le dossier de session");

  const incomingRemaining = await page.evaluate(() => window.__mockIncomingRoot.__listNames());
  assertEqual(incomingRemaining.length, 0, "le dossier entrant est vide après déplacement");

  const toastText = await page.textContent("#toast");
  assertEqual(toastText.includes(expectedFolderName), true, "le toast de succès mentionne le dossier créé");

  // Visionneuse de dossier : le bouton "Voir le dossier de la session"
  // s'active après une création réussie et liste bien les photos déplacées.
  assertEqual(await page.isEnabled("#open-last-session-btn"), true, "le bouton 'voir le dossier' est actif après la session");
  await page.click("#open-last-session-btn");
  await page.waitForSelector("#folder-viewer:not([hidden])");
  const viewerTitle = await page.textContent("#folder-viewer-title");
  assertEqual(viewerTitle.includes(expectedFolderName), true, "le titre de la visionneuse nomme le dossier de session");
  await page.waitForFunction(() => document.querySelectorAll("#folder-viewer-list .folder-viewer-row").length === 2);
  const viewerRowNames = await page.evaluate(() =>
    Array.from(document.querySelectorAll("#folder-viewer-list .folder-viewer-row span")).map((el) => el.textContent),
  );
  assertEqual(viewerRowNames.sort(), ["a_exif.jpg", "b_no_exif.jpg"], "la visionneuse liste les photos de la session");
  await page.click("#folder-viewer-close");
  assertEqual(await page.isHidden("#folder-viewer"), true, "la visionneuse se ferme");

  // Le bouton "Ouvrir" du dossier partagé liste lui les dossiers de session.
  assertEqual(await page.isEnabled("#open-shared-btn"), true, "le bouton 'ouvrir' du dossier partagé est actif");
  await page.click("#open-shared-btn");
  await page.waitForSelector("#folder-viewer:not([hidden])");
  await page.waitForFunction(() => document.querySelectorAll("#folder-viewer-list .folder-viewer-row").length === 1);
  const sharedRowIsDirectory = await page.evaluate(() =>
    document.querySelector("#folder-viewer-list .folder-viewer-row").classList.contains("is-directory"),
  );
  assertEqual(sharedRowIsDirectory, true, "le dossier de session apparaît comme un dossier dans la visionneuse");
  // Fermeture en cliquant en dehors du panneau (sur le fond assombri).
  await page.click("#folder-viewer", { position: { x: 5, y: 5 } });
  assertEqual(await page.isHidden("#folder-viewer"), true, "cliquer en dehors du panneau referme la visionneuse");

  // Scénario complémentaire : IPP inconnu -> pas de sous-dossier dédié,
  // juste "_non identifiee" en fin de nom, un dossier par type de photo
  // (tags) directement dans le dossier partagé.
  await page.evaluate(
    ({ noExifB64 }) => {
      function b64ToFile(b64, name) {
        const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
        return new File([bytes], name, { type: "image/jpeg", lastModified: Date.now() });
      }
      window.__mockIncomingRoot.__addFile("c_unidentified.jpg", b64ToFile(noExifB64, "c_unidentified.jpg"));
    },
    { noExifB64: noExifBytes },
  );
  await page.click("#refresh-btn");
  await page.waitForSelector("#grid .card", { timeout: 5000 });
  await page.click('.card[data-name="c_unidentified.jpg"]');
  await page.fill("#ipp-input", "");
  assertEqual(
    (await page.locator("#tag-chips-dermatose .tag-chip").count()) +
      (await page.locator("#tag-chips-localisation .tag-chip").count()),
    0,
    "aucune puce restante après la session précédente",
  );
  // Tag absent du glossaire : exerce la création d'un tag personnalisé,
  // mémorisé localement pour les prochaines sessions.
  await page.fill("#tag-search-input-dermatose", "TagPersonnalise");
  await page.keyboard.press("Enter");
  assertEqual(await page.locator("#tag-chips-dermatose .tag-chip").count(), 1, "le tag personnalisé devient une puce");
  await page.fill("#date-input", "2026-07-06");
  await page.click("#create-session-btn");
  await page.waitForFunction(() => document.querySelectorAll("#grid .card").length === 0, { timeout: 5000 });

  const expectedUnidentifiedName = "TagPersonnalise_06-07-2026_non identifiee";
  const sharedDirNamesAfter = await page.evaluate(() => window.__mockSharedRoot.__listNames());
  assertEqual(
    sharedDirNamesAfter.includes(expectedUnidentifiedName),
    true,
    `le dossier '${expectedUnidentifiedName}' existe directement dans le dossier partagé (pas de sous-dossier dédié), parmi ${JSON.stringify(sharedDirNamesAfter)}`,
  );
  assertEqual(
    sharedDirNamesAfter.includes("_non_identifiees"),
    false,
    "aucun sous-dossier '_non_identifiees' n'est créé",
  );

  const persistedCustomTags = await page.evaluate(() => window.PD.storage.loadCustomTags());
  assertEqual(
    persistedCustomTags.dermatose.includes("TagPersonnalise"),
    true,
    "le tag personnalisé (dermatose) est mémorisé localement (IndexedDB) pour les prochaines sessions",
  );

  if (consoleErrors.length) {
    console.error("ERREURS CONSOLE DÉTECTÉES :", consoleErrors);
    process.exitCode = 1;
  } else {
    console.log("Aucune erreur console/JS détectée.");
  }

  await browser.close();
  console.log("\nTOUS LES TESTS E2E SONT PASSÉS.");
}

let failures = 0;
function assertEqual(actual, expected, label) {
  if (actual !== expected && JSON.stringify(actual) !== JSON.stringify(expected)) {
    failures += 1;
    console.error(`ÉCHEC: ${label}\n  attendu: ${JSON.stringify(expected)}\n  obtenu : ${JSON.stringify(actual)}`);
  } else {
    console.log(`OK: ${label}`);
  }
}

main()
  .then(() => {
    if (failures > 0) {
      console.error(`\n${failures} assertion(s) ont échoué.`);
      process.exit(1);
    }
  })
  .catch((err) => {
    console.error("ERREUR INATTENDUE :", err);
    process.exit(1);
  });
