import { readFile } from "node:fs/promises";
import { aligned } from "./alignment";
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
    path: "test-results/legacy/" + label + "-" + width + ".png",
    fullPage: true,
    scale: "css",
  });
}
async function open(page: Page) {
  await page.goto("/library");
  await page.getByRole("button", { name: "Open Apple’s 10-K" }).click();
  await expect(page.getByText("Ready", { exact: true })).toBeVisible({
    timeout: 45000,
  });
  await capture(page, "library");
  await page.getByText("Open in Ask").click();
  await expect(page.getByRole("textbox")).toBeVisible();
}
async function ask(page: Page, q: string) {
  const field = page.getByRole("textbox");
  await field.fill(q);
  await field.press("Enter");
  await expect(
    page.locator(".analyst > div[aria-live] .reply").locator(".question"),
  ).toHaveText(q);
}
test("ask and verify the rendered statement cells", async ({ page }) => {
  await open(page);
  await page.locator(".filing button").click();
  await expect(page.getByTestId("page")).toHaveText("Page 1 of 123");
  await page.keyboard.press("Escape");
  for (const [question, amount, number] of [
    ["What were total assets in FY2026?", "404,548", 37],
    ["What was net income in FY2026?", "132,175", 35],
    ["What was operating cash flow in FY2026?", "145,097", 39],
  ] as const) {
    await ask(page, question);
    const reply = page.locator(".analyst > div[aria-live] .reply");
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
      if (number === 37 && zoom === "100")
        await expect(page.getByText("No footnote found")).toBeVisible();
      if (number === 37 && zoom === "100") await capture(page, "assets");
    }
    await page.keyboard.press("Escape");
  }

  await ask(page, "What was operating margin in FY2026?");
  const last = page.locator(".analyst > div[aria-live] .reply");
  await expect(last.locator(".answer")).toHaveText(
    "33.01%.Operating margin for FY2026.",
  );
  const python = last.getByText("Show server-executed Python");
  await python.click();
  const code = last.getByLabel("Python calculation");
  await expect(code).toContainText('Decimal("158063") * 1000000');
  await expect(code).toContainText('Decimal("478834") * 1000000');
  await expect(code).toContainText("result = a / b * 100");
  const pending = page.waitForEvent("download");
  await last.getByRole("link", { name: "Download Python calculation" }).click();
  const file = await pending;
  expect(file.suggestedFilename()).toBe("finproof-calculation.py");
  expect(await readFile(await file.path())).toEqual(
    Buffer.from(await code.innerText(), "utf8"),
  );
  await python.click();
  await last.locator(".inlineValue").click();
  await page.getByLabel("Zoom").selectOption("75");
  await aligned(page, "158,063");
  await capture(page, "calculation");
  const calc = page.getByRole("tab", { name: "Calculation" });
  await calc.focus();
  await calc.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Verification" })).toBeFocused();
  await expect(page.locator(".check")).toHaveCount(8);
  await capture(page, "verification");
  await page.getByLabel("Next page").click();
  await expect(page.getByTestId("page")).toHaveText("Page 36 of 123");
  await page.keyboard.press("Escape");
  await last.locator(".inlineValue").click();
  await expect(page.getByTestId("page")).toHaveText("Page 35 of 123");
  await aligned(page, "158,063");
  await page.keyboard.press("Escape");
  await ask(page, "What was revenue?");
  await page.getByRole("button", { name: /FY2025/ }).click();
  await expect(page.locator(".answer").first()).toContainText("416,161");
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
  await page.getByRole("button", { name: "Expand" }).click();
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
  await page.locator(".filing button").click();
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
  await page.getByRole("button", { name: "Delete apple-10k.pdf" }).click();
  await page
    .getByRole("dialog", { name: "Remove this report?" })
    .getByRole("button", { name: "Remove" })
    .click();
  await expect(page.getByText(/No reports yet/)).toBeVisible();
});

test.describe("high-density display", () => {
  test.use({ deviceScaleFactor: 2 });
  test("fullscreen keeps CSS coordinates separate from canvas pixels", async ({
    page,
  }) => {
    await open(page);
    await page.locator(".suggestions summary").click();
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

test("Source follows a real note and returns to the cited cell", async ({
  page,
}) => {
  test.skip(mock, "Requires live filing upload");
  await page.goto("/library");
  await page
    .locator("input[type=file]")
    .setInputFiles("../datasets/reports/exxonmobil-2024.pdf");
  await expect(page.getByText("Ready", { exact: true })).toBeVisible({
    timeout: 45000,
  });
  await page.getByText("Open in Ask").click();
  await ask(
    page,
    "What was the reported sales and other operating revenue in FY2024?",
  );
  await page.locator(".reply .chip").click();
  await expect(page.getByLabel("Footnotes")).toContainText(
    "Disclosures about Segments",
  );
  await page.getByRole("button", { name: /Note 18 · PDF page 110/ }).click();
  await expect(page.getByTestId("page")).toContainText("Page 110 of");
  await expect(page.getByTestId("highlight")).toHaveCount(0);
  await page.getByRole("button", { name: "Return to cited cell" }).click();
  await expect(page.getByTestId("page")).toContainText("Page 79 of");
  await aligned(page, "339,247");
});
