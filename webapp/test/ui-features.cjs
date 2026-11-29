// Vérifie les quatre ajouts repris de l'application de bureau : groupement
// par jour, agrandissement d'une vignette, raccourcis clavier (Entrée
// contextuelle, Échap) et barre de progression pendant le chargement des
// dates EXIF.
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

const PAGE_URL = "file://" + path.resolve(__dirname, "..", "index.html");

let failures = 0;
function assertEqual(actual, expected, label) {
  if (actual !== expected && JSON.stringify(actual) !== JSON.stringify(expected)) {
    failures += 1;
    console.error(`ÉCHEC: ${label}\n  attendu: ${JSON.stringify(expected)}\n  obtenu : ${JSON.stringify(actual)}`);
  } else {
    console.log(`OK: ${label}`);
  }
}

function makeDirHandleSource() {
  // Exécuté dans la page : sérialisé en chaîne pour page.evaluate.
  return function makeDirHandle(name) {
    const children = new Map();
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
        for (const [n, e] of children) yield e.kind === "file" ? makeFileHandle(n, e.file) : e.handle;
      },
      async getFileHandle(n, o) {
        const e = children.get(n);
        if (e && e.kind === "file") return makeFileHandle(n, e.file);
        if (!o || !o.create) {
          const err = new Error("nf");
          err.name = "NotFoundError";
          throw err;
        }
        const f = new File([], n);
        children.set(n, { kind: "file", file: f });
        return makeFileHandle(n, f);
      },
      async getDirectoryHandle(n, o) {
        const e = children.get(n);
        if (e && e.kind === "dir") return e.handle;
        if (!o || !o.create) {
          const err = new Error("nf");
          err.name = "NotFoundError";
          throw err;
        }
        const sub = makeDirHandle(n);
        children.set(n, { kind: "dir", handle: sub });
        return sub;
      },
      async removeEntry(n) {
        children.delete(n);
      },
      __addFile(n, f) {
        children.set(n, { kind: "file", file: f });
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
  };
}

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

  const sourcePaths = {
    "p1.jpg": "/tmp/burst_p1.jpg",
    "p2.jpg": "/tmp/burst_p2.jpg",
    "p3.jpg": "/tmp/burst_p3.jpg",
    "p4.jpg": "/tmp/burst_p4.jpg",
    "p5.jpg": "/tmp/burst_p5.jpg",
    "day_old.jpg": "/tmp/day_old.jpg",
  };
  const files = Object.entries(sourcePaths).map(([name, srcPath]) => ({
    name,
    b64: fs.readFileSync(srcPath).toString("base64"),
  }));

  await page.evaluate(
    ({ files, makeDirHandleStr }) => {
      window.PD.storage.saveHandle = async () => {};
      window.PD.storage.loadHandle = async () => null;
      // eslint-disable-next-line no-eval
      const makeDirHandle = eval(`(${makeDirHandleStr})`);

      function b64ToFile(b64, name, lastModified) {
        const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
        return new File([bytes], name, { type: "image/jpeg", lastModified });
      }

      const incomingRoot = makeDirHandle("incoming-mock");
      files.forEach(({ name, b64 }, index) => {
        incomingRoot.__addFile(name, b64ToFile(b64, name, 1000 * (index + 1)));
      });
      const sharedRoot = makeDirHandle("partage-mock");
      const q = [incomingRoot, sharedRoot];
      window.showDirectoryPicker = async () => q.shift();

      // Les images de test sont minuscules : la lecture EXIF y est quasi
      // instantanée, ce qui rendrait le passage de la barre de progression
      // par l'état "visible" impossible à observer de façon fiable. Un
      // léger délai artificiel la rend observable sans changer le
      // comportement réel (juste plus lent ici que sur de vraies photos).
      const realReadCaptureDate = window.PD.exif.readCaptureDate;
      window.PD.exif.readCaptureDate = async (file) => {
        await new Promise((resolve) => setTimeout(resolve, 400));
        return realReadCaptureDate(file);
      };
    },
    { files, makeDirHandleStr: makeDirHandleSource().toString() },
  );

  await page.click("#incoming-btn");
  await page.click("#shared-btn");
  await page.waitForSelector("#grid .card", { timeout: 5000 });

  // -- barre de progression : visible pendant le chargement des dates,
  // avec un libellé "fait / total", masquée une fois terminé.
  const progressSeenVisible = await page.evaluate(() => !document.getElementById("progress-bar").hidden);
  assertEqual(progressSeenVisible, true, "la barre de progression est visible pendant le chargement des dates");
  const progressLabel = await page.textContent("#progress-bar-label");
  assertEqual(/\/ 6$/.test(progressLabel), true, `le libellé indique un total de 6 photos : ${progressLabel}`);

  await page.waitForFunction(() => document.getElementById("progress-bar").hidden, { timeout: 5000 });
  assertEqual(true, true, "la barre de progression se masque une fois le chargement terminé");

  // -- groupement par jour : p1..p5 le 06/07/2026, day_old.jpg le 05/07/2026.
  await page.waitForFunction(() => document.querySelectorAll(".day-header").length === 2, { timeout: 5000 });
  const headers = await page.evaluate(() => Array.from(document.querySelectorAll(".day-header")).map((h) => h.textContent));
  assertEqual(headers.length, 2, "deux groupes de jour affichés");
  assertEqual(headers[0].includes("6 juillet 2026"), true, `le groupe le plus récent (6 juillet) apparaît en premier : ${headers[0]}`);
  assertEqual(headers[0].includes("(5 photo(s))"), true, `le groupe du 6 juillet contient 5 photos : ${headers[0]}`);
  assertEqual(headers[1].includes("5 juillet 2026"), true, `le groupe le plus ancien (5 juillet) apparaît en second : ${headers[1]}`);
  assertEqual(headers[1].includes("(1 photo(s))"), true, `le groupe du 5 juillet contient 1 photo : ${headers[1]}`);

  // -- agrandissement d'une vignette : le clic sur "Zoom" ouvre la
  // visionneuse sans sélectionner la photo (pas de propagation du clic).
  await page.click('.card[data-name="p1.jpg"] .card-zoom-btn');
  await page.waitForSelector("#image-lightbox:not([hidden])", { timeout: 3000 });
  const lightboxTitle = await page.textContent("#lightbox-title");
  assertEqual(lightboxTitle, "p1.jpg", "le titre de l'agrandissement nomme la bonne photo");
  const isSelectedAfterZoom = await page.evaluate(
    () => document.querySelector('.card[data-name="p1.jpg"]').classList.contains("selected"),
  );
  assertEqual(isSelectedAfterZoom, false, "cliquer sur Zoom ne sélectionne pas la photo");

  // Échap ferme l'agrandissement.
  await page.keyboard.press("Escape");
  assertEqual(await page.isHidden("#image-lightbox"), true, "Échap referme l'agrandissement");

  // Fermeture en cliquant en dehors du panneau.
  await page.click('.card[data-name="p1.jpg"] .card-zoom-btn');
  await page.waitForSelector("#image-lightbox:not([hidden])");
  await page.click("#image-lightbox", { position: { x: 5, y: 5 } });
  assertEqual(await page.isHidden("#image-lightbox"), true, "cliquer en dehors du panneau referme l'agrandissement");

  // -- raccourcis clavier : Entrée sans sélection cherche une rafale.
  // (défocalise sans cliquer sur la page : "body" couvre toute la grille,
  // un clic dessus atterrirait en fait sur une carte sous le point central)
  await page.evaluate(() => document.activeElement && document.activeElement.blur());
  await page.keyboard.press("Enter");
  let selected = await page.evaluate(() =>
    Array.from(document.querySelectorAll(".card.selected")).map((el) => el.dataset.name).sort(),
  );
  assertEqual(selected, ["p1.jpg", "p2.jpg"], "Entrée sans sélection déclenche la recherche de rafale");

  // Entrée avec une sélection en place crée la session.
  await page.fill("#ipp-input", "555555");
  await page.evaluate(() => document.activeElement && document.activeElement.blur());
  await page.keyboard.press("Enter");
  await page.waitForFunction(() => document.querySelectorAll("#grid .card.selected").length === 0, {
    timeout: 5000,
  });
  const toastText = await page.textContent("#toast");
  assertEqual(toastText.includes("555555"), true, "Entrée avec une sélection crée la session (IPP dans le toast)");

  if (consoleErrors.length) {
    console.error("ERREURS CONSOLE DÉTECTÉES :", consoleErrors);
    failures += 1;
  }

  await browser.close();
  if (failures > 0) {
    console.error(`\n${failures} assertion(s) ont échoué.`);
    process.exit(1);
  }
  console.log("\nTOUS LES TESTS DES NOUVELLES FONCTIONNALITÉS SONT PASSÉS.");
}

main().catch((err) => {
  console.error("ERREUR INATTENDUE :", err);
  process.exit(1);
});
