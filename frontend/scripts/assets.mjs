import { mkdirSync, copyFileSync, writeFileSync } from "node:fs";
mkdirSync("public", { recursive: true });
copyFileSync(
  "node_modules/pdfjs-dist/build/pdf.worker.min.mjs",
  "public/pdf.worker.min.mjs",
);
const filename = "apple-10k.pdf";
copyFileSync("../datasets/reports/" + filename, "public/" + filename);
copyFileSync("node_modules/pdfjs-dist/build/pdf.min.mjs", "public/pdf.min.mjs");

// The shared demo summary can omit the form. Read the sample's cover once
// at build time so the live and recorded views use the same filing metadata.
const { getDocument } = await import("pdfjs-dist/legacy/build/pdf.mjs");
const sample = await getDocument("public/" + filename).promise;
const cover = (await (await sample.getPage(1)).getTextContent()).items
  .map((item) => item.str?.trim())
  .filter(Boolean);
const registrant = cover.findIndex((line) =>
  /exact name of (the )?registrant/i.test(line),
);
const form = cover
  .find((line) => /^form\s+/i.test(line))
  ?.replace(/^form\s+/i, "");
writeFileSync(
  "public/sample.json",
  JSON.stringify({
    filename,
    company: registrant > 0 ? cover[registrant - 1] : "",
    form: form || null,
    page_count: sample.numPages,
  }),
);
await sample.destroy();
