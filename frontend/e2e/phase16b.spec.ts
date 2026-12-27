import fs from "node:fs";
import path from "node:path";
import { expect, test } from "@playwright/test";

const shotDir = path.resolve("test-results", "p16b");

for (const width of [1280, 375]) {
  for (const theme of ["light", "dark"] as const) {
    test(`phase 16b statement+footnote, narrative citations & mobile layout · ${width} ${theme}`, async ({
      page,
    }) => {
      test.setTimeout(120000);
      await page.setViewportSize({ width, height: width === 375 ? 812 : 900 });
      await page.emulateMedia({ colorScheme: theme });
      await page.goto("/", { waitUntil: "domcontentloaded" });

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

      // 1. Combined statement + footnote question
      const qCombined =
        "What percentage of Apple's total net sales in FY2026 came from iPhone net sales in Note 2?";
      await page.getByRole("textbox", { name: "Question" }).fill(qCombined);
      await page.getByRole("button", { name: "Ask question" }).click();

      await expect(page.getByText("Verified").first()).toBeVisible({
        timeout: 30000,
      });
      await expect(
        page.getByRole("button", { name: /53\.07%, view source/i }),
      ).toBeVisible({ timeout: 30000 });
      await expect(page.getByText(/Note 2/).first()).toBeVisible();

      // Verify Python calculation emits sanitized footnote metadata and byte-exact download URI
      const firstReply = page.locator("article.reply").first();
      await firstReply.getByText("Show server-executed Python").click();
      const preText = await firstReply.getByLabel("Python calculation").innerText();
      expect(preText).toContain("# footnote Note 2");
      expect(preText).toContain("# revenue FY2026");
      const href = await firstReply
        .getByRole("link", { name: "Download Python calculation" })
        .getAttribute("href");
      expect(href).toBeTruthy();
      expect(decodeURIComponent(href!.split(",")[1])).toBe(preText);

      // Click footnote operand chip -> Source dialog shows Note 2 badge, PDF highlight & return button
      await firstReply.getByRole("button", { name: "Source 1" }).click();
      const dialog = page.getByRole("dialog", { name: "Source view" });
      await expect(dialog).toBeVisible();
      await expect(dialog.locator(".highlight")).toBeVisible({ timeout: 15000 });
      await expect(
        dialog.locator("#detail").getByText("Note 2", { exact: true }),
      ).toBeVisible();
      await expect(
        dialog.locator("#detail").getByRole("button", { name: /Return to originating statement/i }),
      ).toBeVisible();
      await dialog
        .locator("#detail")
        .getByRole("button", { name: /Return to originating statement/i })
        .click();
      await expect(
        dialog.locator("#detail").getByText("Statement", { exact: true }),
      ).toBeVisible();
      await dialog.getByRole("button", { name: "Close evidence" }).click();
      await expect(dialog).toBeHidden();

      // 2. Combined table + narrative attribution question
      const qNar =
        "What was the change in Apple's research and development expenses between FY2025 and FY2026, and what reasons did management provide?";
      await page.getByRole("textbox", { name: "Question" }).fill(qNar);
      await page.getByRole("button", { name: "Ask question" }).click();

      await expect(
        page.getByRole("button", { name: /11,215,000,000 USD, view source/i }),
      ).toBeVisible({ timeout: 30000 });
      const narReply = page.locator("article.reply").first();
      await expect(
        narReply.getByRole("region", { name: "Narrative disclosure" }),
      ).toBeVisible();
      await expect(narReply.getByText("Source-backed narrative")).toBeVisible();
      await expect(
        narReply.getByText(/investments in artificial intelligence/i),
      ).toBeVisible();

      const noOverflow = await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      );
      expect(noOverflow).toBe(true);

      fs.mkdirSync(shotDir, { recursive: true });
      await page.screenshot({
        path: path.join(shotDir, `p16b-analyst-${width}-${theme}.png`),
      });

      // Open narrative passage citation in PDF Source viewer and verify highlight
      await narReply.getByRole("button", { name: /Inspect passage/i }).first().click();
      await expect(dialog).toBeVisible();
      await expect(dialog.locator(".highlight")).toBeVisible({ timeout: 15000 });
      await expect(
        dialog.locator("#detail").getByText(/Verified verbatim against PDF span/i),
      ).toBeVisible();

      await page.screenshot({
        path: path.join(shotDir, `p16b-source-narrative-${width}-${theme}.png`),
      });
      await dialog.getByRole("button", { name: "Close evidence" }).click();
    });
  }
}
