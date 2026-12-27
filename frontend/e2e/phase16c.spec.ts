import fs from "node:fs";
import path from "node:path";
import { expect, test } from "@playwright/test";

const shotDir = path.resolve("test-results", "p16c");
const msftPdf = path.resolve("..", "datasets", "reports", "microsoft-2025.pdf");

for (const width of [1280, 375]) {
  for (const theme of ["light", "dark"] as const) {
    test(`phase 16c multi-document comparison workspace & cross-PDF citations · ${width} ${theme}`, async ({
      page,
    }) => {
      test.setTimeout(150000);
      await page.setViewportSize({ width, height: width === 375 ? 812 : 900 });
      await page.emulateMedia({ colorScheme: theme });
      await page.goto("/", { waitUntil: "domcontentloaded" });

      // 1. Add Apple sample in current session
      await page.getByRole("button", { name: /Open Apple’s 10-K/i }).click();
      await expect(
        page.getByRole("heading", {
          name:
            width === 375
              ? /Ask Apple’s 10-K/i
              : /Ask about Apple’s financials/i,
        }),
      ).toBeVisible({
        timeout: 45000,
      });

      // 2. Upload Microsoft FY2025 10-K in Library
      await page.goto("/library", { waitUntil: "domcontentloaded" });
      await page.locator('input[type="file"]').setInputFiles(msftPdf);
      const msftRow = page.locator(".report", { hasText: /MICROSOFT CORPORATION/i });
      await expect(msftRow.getByText("Ready")).toBeVisible({
        timeout: 60000,
      });

      // 3. Return to Analyst and enable Compare reports mode
      await page.goto("/analyst", { waitUntil: "domcontentloaded" });
      await expect(page.getByRole("button", { name: /Compare reports/i })).toBeVisible({
        timeout: 20000,
      });
      await page.getByRole("button", { name: /Compare reports/i }).click();
      const boxes = page.locator(".compareList input[type='checkbox']");
      await expect(boxes).toHaveCount(2);
      await boxes.nth(0).check();
      await boxes.nth(1).check();
      await expect(page.getByText("Compare across 2 selected filings.")).toBeVisible();

      // 4. Ask cross-document margin comparison question
      const q =
        "Compare Apple's FY2026 operating margin and Microsoft's FY2025 operating margin in percentage points.";
      await page.getByRole("textbox", { name: "Question" }).fill(q);
      await page.getByRole("button", { name: "Ask question" }).click();

      await expect(page.getByText("Verified").first()).toBeVisible({
        timeout: 30000,
      });
      await expect(
        page.getByRole("button", { name: /-12\.61 percentage points, view source/i }),
      ).toBeVisible({ timeout: 30000 });
      await expect(
        page.getByRole("note").filter({ hasText: /Fiscal year-end dates:/i }),
      ).toBeVisible();

      const reply = page.locator("article.reply").first();
      await reply.getByText("Show server-executed Python").click();
      const preText = await reply.getByLabel("Python calculation").innerText();
      expect(preText).toContain("# doc_1");
      expect(preText).toContain("# doc_2");
      const href = await reply
        .getByRole("link", { name: "Download Python calculation" })
        .getAttribute("href");
      expect(href).toBeTruthy();
      expect(decodeURIComponent(href!.split(",")[1])).toBe(preText);

      const noOverflow = await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      );
      expect(noOverflow).toBe(true);

      fs.mkdirSync(shotDir, { recursive: true });
      await page.screenshot({
        path: path.join(shotDir, `p16c-analyst-${width}-${theme}.png`),
      });

      // 5. Inspect Source 3 (Microsoft operand) and confirm Source dialog switches to Microsoft PDF
      await reply.getByRole("button", { name: "Source 3" }).click();
      const dialog = page.getByRole("dialog", { name: "Source view" });
      await expect(dialog).toBeVisible();
      await expect(dialog.locator(".sourceHeader")).toContainText(/MICROSOFT CORPORATION/i);
      await expect(dialog.locator(".highlight")).toBeVisible({ timeout: 20000 });
      await page.screenshot({
        path: path.join(shotDir, `p16c-source-${width}-${theme}.png`),
      });
      await dialog.getByRole("button", { name: "Close evidence" }).click();
      await expect(dialog).toBeHidden();

      // Active 2-report comparison remains preserved after closing Source view
      await expect(page.getByText("Compare across 2 selected filings.")).toBeVisible();
    });
  }
}
