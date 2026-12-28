// Genera el PDF de un reporte HTML con Chromium (Playwright) y, opcionalmente, una vista previa PNG de la página 1.
// Uso: node pdf.mjs <entrada.html> <salida.pdf> <Letter|A4> "<texto del pie>" [vista_previa.png]
import { createRequire } from "module";
import { pathToFileURL } from "url";
const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const [, , input, output, format = "Letter", pie = "", png] = process.argv;
const esc = (s) => s.replace(/[&<>]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));

const browser = await chromium.launch();
try {
  const page = await browser.newPage();
  await page.goto(pathToFileURL(input).href, { waitUntil: "load" });
  await page.emulateMedia({ media: "print" });
  await page.pdf({
    path: output,
    format,
    printBackground: true,
    displayHeaderFooter: true,
    headerTemplate: "<span></span>",
    footerTemplate: `<div style="width:100%;font-family:Inter,Helvetica,Arial,sans-serif;font-size:7.5px;color:#666;
      padding:0 16mm;display:flex;justify-content:space-between;">
      <span>${esc(pie)} · Ver aviso legal al final del documento</span>
      <span>Página <span class="pageNumber"></span> de <span class="totalPages"></span></span></div>`,
    margin: { top: "14mm", bottom: "16mm", left: "0mm", right: "0mm" },
  });
  if (png) {
    const w = format === "A4" ? 794 : 816, h = format === "A4" ? 1123 : 1056;
    await page.emulateMedia({ media: "screen" });
    await page.setViewportSize({ width: w, height: h });
    await page.screenshot({ path: png, clip: { x: 0, y: 0, width: w, height: h } });
  }
} finally {
  await browser.close();
}
