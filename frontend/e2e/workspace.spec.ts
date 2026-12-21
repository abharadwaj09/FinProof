import { test, expect, type Page } from "@playwright/test";
const mock = process.env.NEXT_PUBLIC_MOCK === "1";
async function capture(page: Page, label: string) {
  if (mock) return;
  await page.evaluate(() => document.fonts.ready);
  const { width, scroll } = await page.evaluate(() => ({
    width: innerWidth,
    scroll: document.documentElement.scrollWidth,
  }));
  expect(scroll).toBe(width);
  console.log(label, width, "document width", scroll);
  await page.screenshot({
    path: "../docs/screenshots/" + label + "-" + width + ".png",
    fullPage: true,
    scale: "css",
  });
}
async function open(page: Page) {
  await page.goto("/library");
  await page.getByText("Load the Apple demo").click();
  await expect(page.getByText("Ready", { exact: true })).toBeVisible({
    timeout: 45000,
  });
  await capture(page, "library");
  await page.getByText("Open in Analyst").click();
  await expect(page.getByRole("textbox")).toBeVisible();
}
async function ask(page: Page, q: string) {
  const field = page.getByRole("textbox");
  await field.fill(q);
  await field.press("Enter");
  await expect(page.locator(".reply").last().locator(".question")).toHaveText(
    q,
  );
}
async function aligned(page: Page, target: string) {
  const mark = page.getByTestId("highlight");
  await expect(mark).toBeVisible();
  await expect(mark).toBeInViewport({ ratio: 0.95 });
  const items = () =>
    mark.evaluate((m) => {
      const r = m.getBoundingClientRect();
      return [...document.querySelectorAll(".textLayer span")]
        .filter((el) => {
          const b = el.getBoundingClientRect();
          return (
            b.left < r.right &&
            b.right > r.left &&
            b.bottom > r.top &&
            b.top < r.bottom
          );
        })
        .map((el) => el.textContent)
        .join("")
        .trim();
    });
  await expect.poll(items).toContain(target);
  console.log(
    "PDF text",
    await items(),
    "at",
    (await page.getByLabel("Zoom").inputValue()) + "%",
  );
}
test("ask and verify the rendered statement cells", async ({ page }) => {
  await open(page);
  await expect(page.getByTestId("page")).toHaveText("Page 1 of 123");
  for (const [question, amount, number] of [
    ["What were total assets in FY2026?", "404,548", 37],
    ["What was net income in FY2026?", "132,175", 35],
    ["What was operating cash flow in FY2026?", "145,097", 39],
  ] as const) {
    await ask(page, question);
    const reply = page.locator(".reply").last();
    await expect(reply.locator(".answer")).toContainText(amount);
    await reply.locator(".chip").click();
    await expect(page.getByTestId("page")).toHaveText(
      "Page " + number + " of 123",
    );
    for (const zoom of ["75", "100", "200"]) {
      await page.getByLabel("Zoom").selectOption(zoom);
      await expect(page.locator(".paper")).toHaveAttribute("data-zoom", zoom);
      await expect(page.locator(".paper")).toHaveCSS("visibility", "visible");
      await aligned(page, amount);
      if (number === 37 && zoom === "100") await capture(page, "assets");
    }
  }
  await ask(page, "What was operating margin in FY2026?");
  const last = page.locator(".reply").last();
  await expect(last.locator(".answer")).toHaveText(
    "Operating margin for FY2026 was 33.01%.",
  );
  await last.locator(".inlineValue").click();
  await page.getByLabel("Zoom").selectOption("75");
  await aligned(page, "158,063");
  await capture(page, "calculation");
  const calc = page.getByRole("tab", { name: "Calculation" });
  await calc.focus();
  await calc.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Verification" })).toBeFocused();
  await expect(page.locator(".check")).toHaveCount(7);
  await capture(page, "verification");
  await page.getByLabel("Next page").click();
  await expect(page.getByTestId("page")).toHaveText("Page 36 of 123");
  await last.locator(".inlineValue").click();
  await expect(page.getByTestId("page")).toHaveText("Page 35 of 123");
  await aligned(page, "158,063");
  await ask(page, "What was revenue?");
  await page.getByRole("button", { name: "FY2025", exact: true }).click();
  await expect(page.locator(".answer").last()).toContainText("416,161");
});
test("mobile evidence opens and returns to conversation", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await open(page);
  await ask(page, "What were total assets in FY2026?");
  console.log(
    "Loaded fonts",
    await page.evaluate(() =>
      Array.from(document.fonts)
        .filter((f) => f.status === "loaded")
        .map((f) => f.family),
    ),
  );
  await capture(page, "analyst");
  await page.locator(".chip").click();
  await aligned(page, "404,548");
  await capture(page, "assets");
  await page.getByLabel("Close evidence").click();
  await expect(page.getByRole("dialog")).toBeHidden();
});
test("unauthorized PDF has a visible recovery message", async ({ page }) => {
  test.skip(mock, "The mock PDF is a public fixture");
  await page.route("**/documents/*/pdf", async (route) => {
    const req = route.request();
    expect(req.headers()["x-session-id"]).toBeTruthy();
    expect(req.url().includes(req.headers()["x-session-id"])).toBeFalsy();
    await route.fulfill({ status: 403, json: { code: "forbidden" } });
  });
  await open(page);
  await expect(page.locator(".viewer").getByRole("alert")).toContainText(
    "PDF unavailable in this session",
  );
});

test("upload, reject duplicates and delete from the Library", async ({
  page,
}) => {
  test.skip(mock, "Only the live API accepts arbitrary files");
  await page.goto("/library");
  const input = page.locator("input[type=file]");
  await input.setInputFiles("../datasets/reports/apple-10k.pdf");
  await expect(page.getByText("Ready", { exact: true })).toBeVisible({
    timeout: 45000,
  });
  await input.setInputFiles("../datasets/reports/apple-10k.pdf");
  await expect(page.getByText(/already in your library/)).toBeVisible();
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "Delete apple-10k.pdf" }).click();
  await expect(page.getByText(/No reports yet/)).toBeVisible();
});

test.describe("high-density display", () => {
  test.use({ deviceScaleFactor: 2 });
  test("fullscreen keeps CSS coordinates separate from canvas pixels", async ({
    page,
  }) => {
    await open(page);
    await page
      .getByText("What were total assets in FY2026?", { exact: true })
      .click();
    await page.locator(".chip").click();
    await aligned(page, "404,548");
    await page.getByRole("button", { name: "Fullscreen", exact: true }).click();
    await expect(page.locator(".fullscreen")).toBeVisible();
    await aligned(page, "404,548");
    expect(
      await page
        .locator(".paper canvas")
        .evaluate((el: HTMLCanvasElement) => el.width / el.clientWidth),
    ).toBe(2);
    await page.getByLabel("Exit fullscreen").click();
    await expect(page.locator(".fullscreen")).toHaveCount(0);
  });
});
