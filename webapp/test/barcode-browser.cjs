// Vérifie le pipeline complet de lecture de code-barre (downscale ->
// ZXing -> extraction IPP) dans un vrai Chromium, sur une photo de test
// réaliste (grande image contenant un QR code numérique, comme une photo
// de smartphone de l'étiquette patient).
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

async function main() {
  const browser = await chromium.launch({
    executablePath: "/opt/pw-browsers/chromium",
    headless: true,
    args: ["--no-sandbox"],
  });
  const page = await browser.newPage();
  page.on("pageerror", (e) => console.error("pageerror:", e.message));

  // Page minimale qui charge juste les scripts nécessaires au décodage,
  // sans dépendre du reste de l'application.
  const harnessHtml = `<!doctype html><html><head><meta charset="utf-8"></head><body>
    <script src="../js/vendor/zxing.min.js"></script>
    <script src="../js/barcode.js"></script>
  </body></html>`;
  const harnessPath = path.join(__dirname, "_barcode-harness.html");
  fs.writeFileSync(harnessPath, harnessHtml);

  await page.goto("file://" + harnessPath);

  const photoB64 = fs.readFileSync("/tmp/test_photo_with_barcode.jpg").toString("base64");
  const result = await page.evaluate(async (b64) => {
    const bytes = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
    const file = new File([bytes], "label.jpg", { type: "image/jpeg" });
    const texts = await window.PD.barcode.readBarcodeTexts(file);
    const ipp = window.PD.barcode.extractIpp(texts, "^(\\d+)$");
    return { texts, ipp };
  }, photoB64);

  fs.unlinkSync(harnessPath);
  await browser.close();

  console.log("Résultat :", JSON.stringify(result));
  if (result.ipp !== "123456789") {
    console.error(`ÉCHEC : IPP attendu "123456789", obtenu ${JSON.stringify(result.ipp)}`);
    process.exit(1);
  }
  console.log("OK : code-barre décodé correctement depuis une photo réaliste, IPP extrait =", result.ipp);
}

main().catch((err) => {
  console.error("ERREUR INATTENDUE :", err);
  process.exit(1);
});
