// Vérifie que "Trouver une rafale" propose bien le groupe qui apparaît en
// premier dans l'affichage groupé par jour (jour le plus récent en haut),
// et non le groupe qui a le plus petit index dans l'ordre brut d'arrivée
// (state.photos, trié par date de modification de fichier) — ces deux
// ordres divergent dès que des rafales existent sur des jours différents.
// Construit délibérément un cas où ils divergent : le groupe du jour le
// plus ancien arrive en premier (lastModified le plus bas), celui du jour
// le plus récent arrive ensuite.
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

  // Ordre d'arrivée (lastModified croissant) : l'ancien jour EN PREMIER,
  // le plus récent ENSUITE — inverse de l'ordre d'affichage voulu
  // (jour le plus récent en haut). Si le code se basait encore sur l'ordre
  // brut, "Trouver une rafale" proposerait le groupe du jour ancien en
  // premier ; avec l'ordre d'affichage, il doit proposer le jour récent.
  const files = ["oldday_a.jpg", "oldday_b.jpg", "newday_a.jpg", "newday_b.jpg"].map((n) => ({
    name: n,
    b64: fs.readFileSync(`/tmp/${n}`).toString("base64"),
  }));

  await page.evaluate((files) => {
    window.PD.storage.saveHandle = async () => {};
    window.PD.storage.loadHandle = async () => null;
    function b64ToFile(b64, name, lastModified) {
      const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
      return new File([bytes], name, { type: "image/jpeg", lastModified });
    }
    function makeDirHandle(name) {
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
        };
      }
    }

    const incomingRoot = makeDirHandle("incoming-mock");
    // lastModified croissant dans l'ordre donné : oldday_a, oldday_b (jour
    // ancien) arrivent AVANT newday_a, newday_b (jour récent).
    files.forEach(({ name, b64 }, index) => {
      incomingRoot.__addFile(name, b64ToFile(b64, name, 1000 * (index + 1)));
    });
    const sharedRoot = makeDirHandle("partage-mock");
    const q = [incomingRoot, sharedRoot];
    window.showDirectoryPicker = async () => q.shift();
  }, files);

  await page.click("#incoming-btn");
  await page.click("#shared-btn");
  await page.waitForSelector("#grid .card", { timeout: 5000 });
  await page.waitForFunction(() => document.querySelectorAll(".day-header").length === 2, { timeout: 5000 });

  const headers = await page.evaluate(() => Array.from(document.querySelectorAll(".day-header")).map((h) => h.textContent));
  assertEqual(headers[0].includes("6 juillet"), true, `le jour le plus récent (6 juillet) s'affiche en premier : ${headers[0]}`);
  assertEqual(headers[1].includes("5 juillet"), true, `le jour le plus ancien (5 juillet) s'affiche en second : ${headers[1]}`);

  await page.click("#burst-btn");
  const selected = await page.evaluate(() =>
    Array.from(document.querySelectorAll(".card.selected")).map((el) => el.dataset.name).sort(),
  );
  assertEqual(
    selected,
    ["newday_a.jpg", "newday_b.jpg"],
    "la rafale du jour affiché en premier (le plus récent) est proposée en premier, pas celle arrivée en premier",
  );

  if (consoleErrors.length) {
    console.error("ERREURS CONSOLE DÉTECTÉES :", consoleErrors);
    failures += 1;
  }

  await browser.close();
  if (failures > 0) {
    console.error(`\n${failures} assertion(s) ont échoué.`);
    process.exit(1);
  }
  console.log("\nTOUS LES TESTS D'ORDRE DE RAFALE PAR JOUR SONT PASSÉS.");
}

main().catch((err) => {
  console.error("ERREUR INATTENDUE :", err);
  process.exit(1);
});
