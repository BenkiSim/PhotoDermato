// Vérifie le repère visuel des rafales dans la liste et le bouton
// "Trouver une rafale" (sélection non additive, cyclique), avec de vraies
// photos JPEG+EXIF et un ordre d'affichage contrôlé via lastModified.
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

  const files = ["p1.jpg", "p2.jpg", "p3.jpg", "p4.jpg", "p5.jpg"].map((n) => ({
    name: n,
    b64: fs.readFileSync(`/tmp/burst_${n}`).toString("base64"),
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
    // lastModified croissant dans l'ordre p1..p5 : fixe l'ordre d'affichage
    // (tri par ordre d'arrivée) indépendamment des dates EXIF, pour un
    // scénario de test déterministe.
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

  // Attend que toutes les dates EXIF (donc le repère de rafale) soient résolues.
  await page.waitForFunction(() => {
    return Array.from(document.querySelectorAll(".card-date")).every((el) => el.textContent !== "date inconnue");
  });

  // p1+p2 (10h00/10h02) et p4+p5 (11h00/11h01) sont des rafales ; p3,
  // isolée (09h00), ne doit porter aucun repère.
  const classes = await page.evaluate(() => {
    const out = {};
    for (const name of ["p1.jpg", "p2.jpg", "p3.jpg", "p4.jpg", "p5.jpg"]) {
      const el = document.querySelector(`.card[data-name="${name}"]`);
      out[name] = Array.from(el.classList).filter((c) => c.startsWith("burst-"));
    }
    return out;
  });
  assertEqual(classes["p1.jpg"], classes["p2.jpg"], "p1 et p2 portent la même teinte de rafale");
  assertEqual(classes["p3.jpg"], [], "p3 (isolée) ne porte aucun repère de rafale");
  assertEqual(classes["p4.jpg"], classes["p5.jpg"], "p4 et p5 portent la même teinte de rafale");
  assertEqual(classes["p1.jpg"][0] !== classes["p4.jpg"][0], true, "les deux rafales alternent de teinte");

  assertEqual(await page.isEnabled("#burst-btn"), true, "le bouton rafale est actif");

  // Premier clic : sélectionne la rafale la plus haute dans l'affichage (p1+p2).
  await page.click("#burst-btn");
  let selected = await page.evaluate(() =>
    Array.from(document.querySelectorAll(".card.selected")).map((el) => el.dataset.name).sort(),
  );
  assertEqual(selected, ["p1.jpg", "p2.jpg"], "premier clic sélectionne p1+p2");

  // Deuxième clic : remplace par la rafale suivante (p4+p5), pas de cumul.
  await page.click("#burst-btn");
  selected = await page.evaluate(() =>
    Array.from(document.querySelectorAll(".card.selected")).map((el) => el.dataset.name).sort(),
  );
  assertEqual(selected, ["p4.jpg", "p5.jpg"], "deuxième clic sélectionne p4+p5 (remplace, pas de cumul)");

  // Troisième clic : reboucle sur la première rafale.
  await page.click("#burst-btn");
  selected = await page.evaluate(() =>
    Array.from(document.querySelectorAll(".card.selected")).map((el) => el.dataset.name).sort(),
  );
  assertEqual(selected, ["p1.jpg", "p2.jpg"], "troisième clic reboucle sur p1+p2");

  if (consoleErrors.length) {
    console.error("ERREURS CONSOLE DÉTECTÉES :", consoleErrors);
    failures += 1;
  }

  await browser.close();
  if (failures > 0) {
    console.error(`\n${failures} assertion(s) ont échoué.`);
    process.exit(1);
  }
  console.log("\nTOUS LES TESTS RAFALE SONT PASSÉS.");
}

main().catch((err) => {
  console.error("ERREUR INATTENDUE :", err);
  process.exit(1);
});
