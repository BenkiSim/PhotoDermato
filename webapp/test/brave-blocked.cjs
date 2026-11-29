// Simule le cas Brave : window.showDirectoryPicker existe (donc la
// détection de support ne bloque pas tout) mais l'appel est rejeté, comme
// documenté quand la fonctionnalité est désactivée par défaut. Vérifie
// que l'IHM affiche un message clair plutôt que de rester silencieuse ou
// de lever une exception non gérée.
const { chromium } = require("playwright");
const path = require("path");

const PAGE_URL = "file://" + path.resolve(__dirname, "..", "index.html");

async function main() {
  const browser = await chromium.launch({
    executablePath: "/opt/pw-browsers/chromium",
    headless: true,
    args: ["--no-sandbox"],
  });
  const page = await browser.newPage();

  const unhandledRejections = [];
  page.on("pageerror", (e) => unhandledRejections.push(e.message));

  await page.goto(PAGE_URL);
  await page.evaluate(() => {
    window.showDirectoryPicker = async () => {
      const err = new Error("File System Access is disabled");
      err.name = "SecurityError";
      throw err;
    };
  });

  await page.click("#incoming-btn");
  await page.waitForSelector("#toast:not([hidden])", { timeout: 3000 });
  const toastText = await page.textContent("#toast");
  const toastIsError = await page.evaluate(() => document.getElementById("toast").classList.contains("error"));

  let failures = 0;
  function check(cond, label) {
    if (!cond) {
      failures += 1;
      console.error("ÉCHEC:", label);
    } else {
      console.log("OK:", label);
    }
  }

  check(toastText.includes("brave://flags"), "le message d'erreur mentionne brave://flags");
  check(toastIsError, "le toast est bien affiché en mode erreur");
  check(unhandledRejections.length === 0, "aucune exception JS non gérée (page reste fonctionnelle)");

  await browser.close();
  if (failures > 0) {
    console.error(`\n${failures} assertion(s) ont échoué.`);
    process.exit(1);
  }
  console.log("\nTOUS LES TESTS 'Brave bloqué' SONT PASSÉS.");
}

main().catch((err) => {
  console.error("ERREUR INATTENDUE :", err);
  process.exit(1);
});
