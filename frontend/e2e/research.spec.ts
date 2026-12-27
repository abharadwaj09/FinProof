import { test, expect } from "@playwright/test";
import { readFile } from "node:fs/promises";
test("compare a filing and a disclosure, inspect inputs and export evidence", async ({
  page,
}) => {
  test.skip(process.env.NEXT_PUBLIC_MOCK === "1", "Live filing research");
  await page.goto("/library");
  await page.getByRole("button", { name: "Open Apple’s 10-K" }).click();
  await expect(page.getByText("Ready", { exact: true })).toHaveCount(1, {
    timeout: 45000,
  });
  await page
    .locator("input[type=file]")
    .setInputFiles("../datasets/reports/jnj-2024.pdf");
  await expect(page.getByText("Ready", { exact: true })).toHaveCount(2, {
    timeout: 45000,
  });
  await page.getByText("Inspect disclosures and compare reports").click();
  await page
    .getByLabel("Compare with (optional)")
    .selectOption({ label: "apple-10k.pdf" });
  for (const [field, label] of [
    ["First figure", "Inventories (Notes 1 and 3) · FY2024"],
    ["Second figure", "Total net sales · FY2026"],
  ]) {
    const select = page.getByLabel(field);
    const choice = select.locator("option").filter({ hasText: label });
    await expect(choice).toHaveCount(1);
    await select.selectOption((await choice.getAttribute("value"))!);
  }
  await page.getByLabel("Search filing text").fill("litigation");
  await page.getByRole("button", { name: "Inspect evidence" }).click();
  await expect(page.getByText("Select the same mapped metric.")).toBeVisible();
  await expect(
    page.getByText("Components sum to the statement amount"),
  ).toBeVisible();
  await page
    .getByText("Gross profit divided by reconciled revenue", { exact: false })
    .click();
  await page.getByRole("button", { name: /Note 3 · PDF page 70/ }).click();
  await expect(page.getByTestId("page")).toContainText("Page 70 of");
  await page.keyboard.press("Escape");
  const pending = page.waitForEvent("download");
  await page.getByText("Download evidence report").click();
  const file = await pending;
  const json = JSON.parse(await readFile(await file.path(), "utf8"));
  expect(json.reports[1].steps[1].answer).toBe("48.79%");
  expect(json.reports[0].passages.length).toBeGreaterThan(0);
  await page.setViewportSize({ width: 375, height: 820 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(
    375,
  );
});
