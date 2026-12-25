import { createRequire } from "node:module";
import fs from "node:fs";
import path from "node:path";

const require = createRequire("d:/FinProof/FinProof/frontend/package.json");
const { chromium } = require("@playwright/test");

const outDir = "d:/FinProof/FinProof/evaluation/phase19b/screenshots";
fs.mkdirSync(outDir, { recursive: true });

const base = "http://localhost:3000";
const browser = await chromium.launch();
const results = {};

try {
  const ctx = await browser.newContext({
    viewport: { width: 1440, height: 920 },
    colorScheme: "light",
  });
  const page = await ctx.newPage();

  // 1. Welcome Light + Dark
  await page.goto(base + "/", { waitUntil: "networkidle" });
  await page.screenshot({ path: path.join(outDir, "01_welcome_light.png") });
  results.welcome_light = await page.getByRole("heading", { name: /Make sense of/i }).isVisible();

  await page.getByRole("button", { name: /Appearance/i }).click();
  await page.getByRole("dialog", { name: "Appearance" }).getByRole("button", { name: /Dark/i }).click();
  await page.waitForTimeout(200);
  await page.screenshot({ path: path.join(outDir, "02_welcome_dark.png") });
  await page.getByRole("button", { name: /Appearance/i }).click();
  await page.getByRole("dialog", { name: "Appearance" }).getByRole("button", { name: /Light/i }).click();
  await page.waitForTimeout(200);

  // 2. Load explicit Apple sample -> Analyst workspace
  await page.getByRole("button", { name: /Open Apple’s 10-K/i }).click();
  await page.getByRole("textbox", { name: "Question" }).waitFor({ timeout: 45000 });
  results.sample_loaded = true;

  // 3. Multi-hop verified answer + intermediate steps + Python download
  await page.getByRole("textbox", { name: "Question" }).fill("How did Apple's gross margin change from FY2025 to FY2026?");
  await page.getByRole("button", { name: "Ask question" }).click();
  await page.getByText("Verified").first().waitFor({ timeout: 30000 });
  await page.waitForTimeout(350);
  await page.screenshot({ path: path.join(outDir, "03_analyst_multihop_light.png") });
  results.multihop_verified = await page.getByText("Verified").first().isVisible();
  results.python_download_present = (await page.locator('a[download="finproof-calculation.py"]').count()) > 0;

  // 4. Open exact operand citation in PDF Source Viewer
  await page.getByRole("button", { name: /percentage points, view source/i }).click();
  const dialog = page.getByRole("dialog", { name: "Source view" });
  await dialog.waitFor({ timeout: 15000 });
  await page.waitForTimeout(1200);
  await page.screenshot({ path: path.join(outDir, "04_source_pdf_light.png") });
  results.source_highlight_visible = (await dialog.getByTestId("highlight").count()) > 0;
  await dialog.getByRole("button", { name: "Close evidence" }).click();

  // 5. Unsupported / ambiguous question -> refusal
  await page.getByRole("textbox", { name: "Question" }).fill("What was Apple's FY2027 revenue?");
  await page.getByRole("button", { name: "Ask question" }).click();
  await page.getByText(/Insufficient evidence|Try another/i).first().waitFor({ timeout: 20000 });
  results.refusal_handled = true;

  // 6. Statements page
  await page.goto(base + "/statements", { waitUntil: "networkidle" });
  await page.waitForTimeout(600);
  await page.screenshot({ path: path.join(outDir, "05_statements_light.png") });
  results.statements_visible = await page.getByRole("heading", { name: "Statements" }).isVisible();

  // 7. My Reports / Library
  await page.goto(base + "/library", { waitUntil: "networkidle" });
  await page.waitForTimeout(400);
  await page.screenshot({ path: path.join(outDir, "06_library_light.png") });
  results.library_visible = await page.getByRole("heading", { name: "My Reports" }).isVisible();

  // 8. Benchmark Lab
  await page.goto(base + "/benchmark", { waitUntil: "networkidle" });
  await page.waitForTimeout(500);
  await page.screenshot({ path: path.join(outDir, "07_benchmark_light.png") });
  results.benchmark_visible = await page.getByRole("heading", { name: "Benchmark Lab" }).isVisible();

  console.log(JSON.stringify({ ok: true, results }, null, 2));
} finally {
  await browser.close();
}
