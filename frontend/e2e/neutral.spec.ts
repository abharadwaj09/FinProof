import { test, expect, type Page } from "@playwright/test";

async function neutral(page: Page) {
  await expect(
    page.getByRole("heading", { name: "Make sense of annual reports." }),
  ).toBeVisible();
  await expect(
    page.getByText(/Selectable text only|Choose a PDF with selectable text/),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Upload annual report" }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Open Apple’s 10-K" }),
  ).toBeEnabled();
  const text = await page.locator("body").innerText();
  expect(text.replace("Open Apple’s 10-K", "")).not.toMatch(
    /apple|aapl|fy2026|10-k/i,
  );
  await expect(
    page.locator(".viewer, .suggestions, .statementTabs"),
  ).toHaveCount(0);
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(page.viewportSize()!.width);
}

for (const width of [375, 1280])
  for (const theme of ["light", "dark"] as const) {
    test(`neutral entry, upload, sample and switching · ${width} ${theme}`, async ({
      page,
      context,
    }) => {
      test.skip(
        process.env.NEXT_PUBLIC_MOCK === "1",
        "Requires two real filings",
      );
      await page.setViewportSize({ width, height: 850 });
      await page.emulateMedia({ colorScheme: theme });
      let demoRequests = 0;
      page.on("request", (r) => {
        if (r.url().endsWith("/documents/demo")) demoRequests++;
      });
      for (const path of ["/statements", "/source", "/"]) {
        await page.goto(path);
        await neutral(page);
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      }
      expect(demoRequests).toBe(0);
      await page.screenshot({
        path: `test-results/landing-${width}-${theme}.png`,
      });
      const chooser = page.waitForEvent("filechooser");
      await page.getByRole("button", { name: "Upload annual report" }).click();
      await (await chooser).setFiles("../datasets/reports/microsoft-2025.pdf");
      const heading = page.locator("h1"),
        suggestions = page.locator(".suggestions button");
      await expect(heading).toHaveText(/Ask Microsoft's 10-K anything\./i, {
        timeout: 45000,
      });
      await expect(suggestions.first()).toContainText("FY2025");
      const first = await suggestions.allTextContents();
      expect(first.join(" ")).not.toContain("FY2026");
      const picker = page.getByLabel("Selected report");
      await picker.selectOption("");
      await neutral(page);
      await page.getByRole("button", { name: "Open Apple’s 10-K" }).click();
      await expect(heading).toHaveText("Ask Apple's 10-K anything.", {
        timeout: 45000,
      });
      await expect(suggestions.first()).toContainText("FY2026");
      const sample = await picker.inputValue();
      await picker.selectOption({ label: "microsoft-2025.pdf" });
      await expect(heading).toHaveText(/Ask Microsoft's 10-K anything\./i);
      await expect(suggestions).toHaveText(first);
      await page.goto("/source");
      await expect(page.getByTestId("page")).toContainText("Page 1 of ");
      await expect(picker.locator("option:checked")).toHaveText(
        "microsoft-2025.pdf",
      );
      await page.goto("/statements");
      await expect(picker.locator("option:checked")).toHaveText(
        "microsoft-2025.pdf",
      );
      await picker.selectOption(sample);
      await page.goto("/");
      await expect(heading).toHaveText("Ask Apple's 10-K anything.");
      const fresh = await context.newPage();
      await fresh.goto("/");
      await neutral(fresh);
      await fresh.close();
    });
  }

test("legacy saved sample is ignored until an explicit choice, even with a seeded demo", async ({
  page,
}) => {
  test.skip(
    process.env.NEXT_PUBLIC_MOCK === "1",
    "Uses the live session storage namespace",
  );
  const base = (
    process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000"
  ).replace(/\/$/, "");
  await page.addInitScript((key) => {
    localStorage.setItem(key + ".filename", "apple-10k.pdf");
    localStorage.setItem(key + ".selected", "shared");
    localStorage.setItem(key + ".demo", "shared");
  }, "fp." + base);
  let requests = 0;
  await page.route("**/documents/demo", (route) => {
    requests++;
    return route.fulfill({
      json: {
        document_id: "shared",
        is_sample: true,
        company: "Apple Inc.",
        form: null,
        filename: "apple-10k.pdf",
        status: "ready",
      },
    });
  });
  await page.route("**/documents/shared/facts", (route) =>
    route.fulfill({ json: { statements: [], periods: [], margins: {} } }),
  );
  await page.goto("/");
  await neutral(page);
  expect(requests).toBe(0);
  await page.getByRole("button", { name: "Open Apple’s 10-K" }).click();
  await expect(page.locator("h1")).toHaveText("Ask Apple's 10-K anything.");
});
