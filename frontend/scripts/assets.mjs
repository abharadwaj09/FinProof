import { mkdirSync, copyFileSync } from "node:fs";
mkdirSync("public", { recursive: true });
copyFileSync(
  "node_modules/pdfjs-dist/build/pdf.worker.min.mjs",
  "public/pdf.worker.min.mjs",
);
copyFileSync("../datasets/reports/apple-10k.pdf", "public/apple-10k.pdf");
copyFileSync("node_modules/pdfjs-dist/build/pdf.min.mjs", "public/pdf.min.mjs");
