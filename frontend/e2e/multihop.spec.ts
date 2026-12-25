import fs from "node:fs";
import path from "node:path";
import { expect, test } from "@playwright/test";

const shotDir = path.resolve("test-results", "p16a");

for (const width of [1280, 375]) {
  for (const theme of ["light", "dark"] as const) {
    test(`multi-hop analyst workflow, steps, citations and python export · ${width} ${theme}`, async ({
      page,
    }) => {
      test.setTimeout(90000);
      await page.setViewportSize({ width, height: width === 375 ? 812 : 900 });
      await page.emulateMedia({ colorScheme: theme });
      await page.goto("/analyst", { waitUntil: "domcontentloaded" });

      await page.getByRole("button", { name: /Try the Apple sample/i }).click();
      await expect(page.getByText("Ask Apple's 10-K anything.")).toBeVisible({
        timeout: 45000,
      });

      const q1 = "What was the change in gross margin between FY2025 and FY2026?";
      await page.getByRole("textbox", { name: "Question" }).fill(q1);
      await page.getByRole("button", { name: "Ask question" }).click();

      await expect(page.getByText("Verified").first()).toBeVisible({
        timeout: 30000,
      });
      await expect(page.getByText(/1\.88 percentage points/)).toBeVisible();
      await expect(page.getByText("Calculation steps (3)")).toBeVisible();
      await expect(page.locator(".calcSteps").getByText(/S1 − S2/).first()).toBeVisible();

      // All 4 operand source triggers must be rendered without horizontal overflow
      for (let i = 1; i <= 4; i++) {
        await expect(
          page.getByRole("button", { name: `Source ${i}` }).first(),
        ).toBeVisible();
      }
      const noOverflow = await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      );
      expect(noOverflow).toBe(true);

      // Expand Python calculation and verify byte-for-byte download data URI matches displayed code
      await page.getByText("Show Python calculation").click();
      const preText = await page.getByLabel("Python calculation").innerText();
      expect(preText).toContain("step_1 = a / b * 100");
      expect(preText).toContain("step_2 = c / d * 100");
      expect(preText).toContain("result = step_1 - step_2");

      const href = await page
        .getByRole("link", { name: "Download Python calculation" })
        .getAttribute("href");
      expect(href).toBeTruthy();
      expect(decodeURIComponent(href!.split(",")[1])).toBe(preText);

      // Open 3rd operand citation and check Source modal + Calculation tab
      await page.getByRole("button", { name: "Source 3" }).first().click();
      const dialog = page.getByRole("dialog", { name: "Source view" });
      await expect(dialog).toBeVisible();
      await expect(dialog.locator(".highlight")).toBeVisible({ timeout: 15000 });
      await expect(
        dialog.locator("#detail").getByText(/gross profit · FY2025/i),
      ).toBeVisible();

      await dialog.getByRole("tab", { name: "Calculation" }).click();
      await expect(dialog.locator("#detail").getByText("Calculation inputs")).toBeVisible();
      await expect(dialog.locator("#detail").getByText("Intermediate steps")).toBeVisible();
      await expect(dialog.locator("#detail").getByText("S3", { exact: true })).toBeVisible();

      fs.mkdirSync(shotDir, { recursive: true });
      await page.screenshot({
        path: path.join(shotDir, `multihop-source-${width}-${theme}.png`),
      });

      await dialog.getByRole("button", { name: "Close evidence" }).click();
      await expect(dialog).toBeHidden();
      await page.screenshot({
        path: path.join(shotDir, `multihop-analyst-${width}-${theme}.png`),
      });
    });
  }
}
