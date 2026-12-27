import { test, expect } from "@playwright/test";
import { readFileSync } from "node:fs";
import { aligned } from "./alignment";
const mock = process.env.NEXT_PUBLIC_MOCK === "1";
for (const colorScheme of ["light", "dark"] as const) {
  for (const width of [375, 1280]) {
    test(`Editorial screens, keyboard and overflow · ${colorScheme} at ${width}`, async ({
      page,
    }) => {
      await page.emulateMedia({
        colorScheme,
        reducedMotion: width === 375 ? "reduce" : "no-preference",
      });
      const resize = async (w: number) => {
        await page.setViewportSize({ width: w, height: w < 700 ? 844 : 960 });
        await page.evaluate(
          () =>
            new Promise<void>((resolve) =>
              requestAnimationFrame(() =>
                requestAnimationFrame(() => resolve()),
              ),
            ),
        );
      };
      await resize(width);
      const capture = async (label: string) => {
        await page.evaluate(() => document.fonts.ready);
        const dir =
          process.env.CAPTURE_P8_SCREENSHOTS === "1"
            ? "../docs/screenshots/p8"
            : "test-results/p8";
        const path = `${dir}/${label}-${width}-${colorScheme}.png`;
        if (!mock) {
          // Keep the fixed tabs below the last row in the tall reference image.
          if (label === "benchmark" && width === 375) {
            await page.screenshot({
              path: path.replace("benchmark-", "benchmark-viewport-"),
              animations: "disabled",
            });
            const height = await page.evaluate(
              () => document.documentElement.scrollHeight,
            );
            await page.setViewportSize({ width, height });
          }
          await page.screenshot({ path, animations: "disabled" });
        }
        for (const w of [320, 375, 768, 1280, 1440, width]) {
          await resize(w);
          expect(
            await page.evaluate(() => document.documentElement.scrollWidth),
            label + " at " + w,
          ).toBe(w);
          if (w < 700)
            for (const link of await page.locator("nav a").all())
              expect((await link.boundingBox())!.height).toBeGreaterThanOrEqual(
                48,
              );
        }
      };
      await page.goto("/");
      await expect(
        page.getByRole("button", { name: "Upload annual report" }),
      ).toBeVisible();
      await page.getByRole("button", { name: "Open Apple’s 10-K" }).click();
      await expect(
        page.getByRole("heading", {
          name:
            width === 375
              ? /Ask Apple’s 10-K/i
              : /Ask about Apple’s financials/i,
        }),
      ).toBeVisible({ timeout: 45000 });
      await expect(page.locator("html")).toHaveAttribute(
        "data-theme",
        colorScheme,
      );
      await expect(page.locator("footer")).toContainText(
        "Answers are checked against the filing. Not investment advice.",
      );
      await capture("ask");
      if (!mock) {
        const dir =
          process.env.CAPTURE_P8_SCREENSHOTS === "1"
            ? "../docs/screenshots/p8"
            : "test-results/p8";
        await page.locator("aside.rail").screenshot({
          path: `${dir}/navigation-${width}-${colorScheme}.png`,
        });
      }
      await page.locator(".suggestions summary").click();
      await page
        .getByText("What was operating margin in FY2026?", { exact: true })
        .click();
      await expect(page.locator("footer")).toContainText("apple-10k.pdf");
      const trigger = page.locator(".inlineValue").first();
      await expect(trigger).toHaveText("33.01%", { timeout: 45000 });
      await expect(page.locator(".inlineValue")).toHaveCount(1);
      await capture("answer");
      await trigger.focus();
      await page.keyboard.press("Enter");
      if (width === 1280) {
        await aligned(page, "158,063");
      }
      const activeChip = page.locator("#detail .chip[aria-pressed=true]");
      await expect(activeChip).toBeVisible();
      expect(
        await activeChip.evaluate((el) => getComputedStyle(el).color),
      ).toBe(
        await page
          .locator(".trail")
          .evaluate((el) => getComputedStyle(el).color),
      );
      await capture("source");
      if (width === 375) {
        await page.getByText("Expand", { exact: true }).click();
        await expect
          .poll(async () => (await page.getByRole("dialog").boundingBox())?.height)
          .toBeCloseTo(844, 0);
        await aligned(page, "158,063");
        await page.keyboard.press("Escape");
        await expect(page.getByRole("dialog")).toBeVisible();
        await expect(page.getByRole("button", { name: "Expand" })).toHaveAttribute(
          "aria-pressed",
          "false",
        );
      }
      await page.keyboard.press("Escape");
      await expect(trigger).toBeFocused();
      const note = page.getByLabel("Source 2", { exact: true });
      await note.press("Enter");
      if (width === 375) {
        await page.getByRole("button", { name: "Expand" }).click();
      }
      await aligned(page, "478,834");
      if (width === 375) {
        await page.keyboard.press("Escape");
      }
      await page.keyboard.press("Escape");
      await expect(note).toBeFocused();
      await page.getByRole("link", { name: "Statements" }).click();
      if (width === 1280) {
        await expect(
          page.getByText(
            "USD millions, except per-share amounts and shares (in thousands)",
            { exact: true },
          ),
        ).toBeVisible();
      } else {
        await expect(
          page.locator('tr[data-metric="revenue"] td[data-year="FY2026"]'),
        ).toContainText("478,834");
        await page.getByText("View chart data").click();
      }
      await expect(page.locator(".recharts-line-dot")).toHaveCount(3);
      if (width === 375) {
        await page.getByText("Hide chart data").click();
      }
      await capture("statements");
      if (width === 375) {
        await page
          .locator("#statement h2")
          .evaluate((el) => el.scrollIntoView());
        await capture("years");
      }
      await page.getByRole("link", { name: "Benchmark" }).click();
      const benchNav = page.getByRole("navigation", {
        name: "Benchmark views",
      });
      for (const version of ["v1", "v2"]) {
        await page.getByLabel("Question set").selectOption(version);
        for (const system of ["C", "D"]) {
          const { counts } = JSON.parse(
            readFileSync(`../evaluation/p7b/${version}-${system}.json`, "utf8"),
          );
          await benchNav
            .getByRole("button", { name: /System comparison|Systems/ })
            .click();
          for (const [key, fraction] of Object.entries<string>({
            "Numerical accuracy": counts.numeric,
            "Overall accuracy": counts.overall,
            "Over-refusal": counts.over_refusal,
          })) {
            const [n, d] = fraction.split("/").map(Number);
            await expect(page.getByTestId(system + "-" + key)).toHaveText(
              `${n} of ${d} (${((100 * n) / d).toFixed(1)}%)`,
            );
          }
          await benchNav
            .getByRole("button", { name: /By category|Category/ })
            .click();
          for (const [key, fraction] of Object.entries<string>(
            counts.categories,
          )) {
            const [n, d] = fraction.split("/").map(Number);
            const cell = page.getByTestId(system + "-" + key);
            await expect(cell).toHaveText(`${n}/${d}`);
            await expect(cell).toHaveAttribute(
              "title",
              new RegExp(`${n} of ${d} \\(${((100 * n) / d).toFixed(1)}%\\)`),
            );
          }
        }
      }
      await page.evaluate(() => window.scrollTo(0, 0));
      await capture("benchmark");
      await page
        .getByRole("button", { name: "Appearance" })
        .filter({ visible: true })
        .click();
      await page
        .getByRole("dialog", { name: "Appearance" })
        .getByRole("button", {
          name: colorScheme === "dark" ? "Light" : "Dark",
        })
        .click();
      await page.reload();
      await expect(page.locator("html")).toHaveAttribute(
        "data-theme",
        colorScheme === "dark" ? "light" : "dark",
      );
    });
  }
}
test("Pending question keeps the answer area and refusal offers alternatives", async ({
  page,
}) => {
  test.skip(mock, "Requires a live refusal");
  let release!: () => void;
  const wait = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route("**/ask", async (route) => {
    await wait;
    await route.continue();
  });
  await page.goto("/");
  await expect(
    page.getByRole("button", { name: "Upload annual report" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Open Apple’s 10-K" }).click();
  await page
    .getByRole("textbox")
    .fill("What was Microsoft's revenue in FY2026?");
  await page.getByRole("textbox").press("Enter");
  await expect(
    page.locator(".skeleton").getByText("Checking the filing…"),
  ).toBeVisible();
  release();
  await expect(page.getByText("Insufficient evidence")).toBeVisible({
    timeout: 45000,
  });
  await expect(page.getByText("What you could ask instead")).toBeVisible();
});
