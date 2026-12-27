import { test, expect, type Page } from "@playwright/test";

async function neutral(page: Page) {
  await expect(
    page.getByRole("heading", { name: "Make sense of annual reports." }),
  ).toBeVisible();
  await expect(
    page
      .getByText(/Selectable text only|Choose a PDF with selectable text/)
      .filter({ visible: true }),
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

async function neutralStatements(page: Page) {
  await expect(
    page.getByRole("heading", { name: "No report selected" }),
  ).toBeVisible();
  const text = await page.locator("body").innerText();
  expect(text).not.toMatch(/apple|aapl|fy2026|10-k/i);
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
        if (path === "/statements") await neutralStatements(page);
        else await neutral(page);
        await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
      }
      expect(demoRequests).toBe(0);
      await page.screenshot({
        path: `test-results/landing-${width}-${theme}.png`,
      });
      const chooser = page.waitForEvent("filechooser");
      await page.getByRole("button", { name: "Upload annual report" }).click();
      await (await chooser).setFiles("../datasets/reports/microsoft-2025.pdf");
      const msftHeading =
        width === 375
          ? /Ask Microsoft’s 10-K/i
          : /Ask about Microsoft’s financials/i;
      const appleHeading =
        width === 375 ? /Ask Apple’s 10-K/i : /Ask about Apple’s financials/i;
      const heading = page.locator("h1"),
        suggestions = page.locator(".suggestions button");
      await expect(heading).toContainText(msftHeading, {
        timeout: 45000,
      });
      await page.locator(".suggestions summary").click();
      await expect(suggestions.first()).toContainText("FY2025");
      const first = await suggestions.allTextContents();
      expect(first.join(" ")).not.toContain("FY2026");
      const base = (
        process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000"
      ).replace(/\/$/, "");
      await page.evaluate((k) => sessionStorage.removeItem(k), `fp.${base}.selected`);
      await page.goto("/");
      await neutral(page);
      await page.getByRole("button", { name: "Open Apple’s 10-K" }).click();
      await expect(heading).toContainText(appleHeading, {
        timeout: 45000,
      });
      await page.locator(".suggestions summary").click();
      await expect(suggestions.first()).toContainText("FY2026");
      const switcher = page.getByRole("button", { name: /Selected report:/ });
      await expect(switcher).toHaveAttribute(
        "aria-label",
        /apple-10k\.pdf/i,
      );
      await switcher.click();
      const popup = page.getByRole("dialog", { name: "Choose a report" });
      await popup.locator(".pickerItem", { hasText: "microsoft-2025.pdf" }).click();
      await expect(heading).toContainText(msftHeading);
      await page.locator(".suggestions summary").click();
      await expect(suggestions).toHaveText(first);
      await page.goto("/source");
      await expect(page.getByTestId("page")).toContainText("Page 1 of ");
      await expect(
        page.getByRole("button", { name: /Selected report:/ }),
      ).toHaveAttribute("aria-label", /microsoft-2025\.pdf/i);
      await page.goto("/statements");
      await expect(
        page.getByRole("button", { name: /Selected report:/ }),
      ).toHaveAttribute("aria-label", /microsoft-2025\.pdf/i);
      await page.getByRole("button", { name: /Selected report:/ }).click();
      await page
        .getByRole("dialog", { name: "Choose a report" })
        .locator(".pickerItem", { hasText: "apple-10k.pdf" })
        .click();
      await page.goto("/analyst");
      await expect(heading).toContainText(appleHeading);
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
  await expect(page.locator("h1")).toContainText(
    /Ask about Apple’s financials/i,
  );
});
