import { test, expect, type Page } from "@playwright/test";
import { aligned } from "./alignment";
const mock = process.env.NEXT_PUBLIC_MOCK === "1";

async function capture(page: Page, label: string) {
  const width = await page.evaluate(() => innerWidth);
  await page.evaluate(() => document.fonts.ready);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(
    width,
  );
  console.log(label, width, "no page overflow");
  if (!mock)
    await page.screenshot({
      path: `test-results/legacy/statements-${label}-${width}.png`,
      animations: "disabled",
    });
}

for (const width of [1280, 375]) {
  test(`Statements and PDF source at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: width === 375 ? 812 : 960 });
    const batches: number[] = [];
    page.on("request", (req) => {
      if (req.url().endsWith("/calculate/batch"))
        batches.push(req.postDataJSON().programs.length);
      if (req.url().endsWith("/calculate"))
        throw Error("Individual calculation request");
    });
    await page.goto("/library");
    await page.getByRole("button", { name: "Open Apple’s 10-K" }).click();
    await expect(page.getByText("Ready", { exact: true })).toBeVisible({
      timeout: 45000,
    });
    await page.getByRole("link", { name: "Statements" }).click();
    const row = (metric: string) => page.locator(`tr[data-metric="${metric}"]`);
    const cell = (metric: string, year: string) =>
      row(metric).locator(`td[data-year="${year}"]`);
    if (width === 1280) {
      await expect(
        page.getByText(
          "USD millions, except per-share amounts and shares (in thousands)",
          { exact: true },
        ),
      ).toBeVisible();
    } else {
      await expect(cell("revenue", "FY2026")).toHaveText("478,834");
    }
    await expect(cell("revenue", "FY2026")).toHaveText("478,834");
    await expect(cell("net_income", "FY2026")).toHaveText("132,175");
    await expect(row("revenue").locator(".change")).toHaveText("15.06%");
    await expect(row("net_income").locator(".change")).toHaveText("18.00%");
    if (width === 1280) {
      await expect(page.locator(".recharts-line-dot")).toHaveCount(3);
    }
    await expect(page.locator(".recharts-bar-rectangle path")).toHaveCount(6);
    await capture(page, "income");
    await page.getByText("View chart data").click();
    await expect(page.locator(".recharts-line-dot")).toHaveCount(3);
    await expect(page.locator(".plotData .change")).toHaveText([
      "31.51%",
      "31.97%",
      "33.01%",
    ]);
    await page
      .getByRole("tab", { name: width === 375 ? "Balance" : "Balance sheet" })
      .click();
    await expect(cell("total_assets", "FY2024")).toHaveText("Not presented");
    await expect(row("retained_earnings")).toContainText("n/a");
    await expect(row("total_assets").locator(".change")).toHaveText("12.61%");
    await expect(page.locator(".groupValues tr")).toHaveCount(5);
    await expect(
      page.locator(".composition .balanceStrips button"),
    ).toHaveCount(5);
    await capture(page, "balance");
    await cell("total_assets", "FY2026").getByRole("button").click();
    await expect(page.getByText(/Printed page 34/)).toBeVisible();
    await expect(page.getByTestId("page")).toHaveText("Page 37 of 123");
    if (width === 375) {
      const excerpt = page.locator(".mobileExcerpt");
      await expect(excerpt).toBeVisible();
      await expect(excerpt.locator("tr.highlighted")).toContainText("404,548");
      await page.getByRole("button", { name: "Expand" }).click();
      await expect(page.locator(".pdfScroll")).toBeVisible();
      await expect(page.getByTestId("highlight")).toBeVisible();
    }
    await aligned(page, "404,548");
    await capture(page, "evidence");
    await page.getByLabel("Close evidence").click();
    await page.getByRole("tab", { name: "Cash flow" }).click();
    await expect(cell("term_debt_issuance_net", "FY2026")).toHaveText("—");
    await expect(
      page.getByText("Unmapped", { exact: true }).first(),
    ).toBeVisible();
    await capture(page, "cash-flow");
    console.log("programs per request", batches);
    expect(batches).toEqual(mock ? [] : [72]);
  });
}
