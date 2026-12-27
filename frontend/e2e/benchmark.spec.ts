import { test, expect } from "@playwright/test";
import { readFileSync, readdirSync } from "node:fs";
import snapshot from "../../docs/apple_benchmark.json";
const mock = process.env.NEXT_PUBLIC_MOCK === "1";
type Row = {
  correct: boolean;
  expected_value: string | null;
  category: string;
};
for (const width of [1280, 375]) {
  test(`Benchmark results agree with files at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: width === 375 ? 812 : 960 });
    await page.goto("/benchmark");
    await expect(
      page.getByRole("heading", {
        name: /Multi-filing generalization & safety/i,
      }),
    ).toBeVisible();
    const benchNav = page.getByRole("navigation", { name: "Benchmark views" });
    const systemsTab = benchNav.getByRole("button", {
      name: /System comparison|Systems/,
    });
    const categoryTab = benchNav.getByRole("button", {
      name: /By category|Category/,
    });
    const detailsTab = benchNav.getByRole("button", {
      name: /Run details|Misses/,
    });
    await systemsTab.click();
    const archive = JSON.parse(
      readFileSync("../evaluation/p7b/v2-D.json", "utf8"),
    );
    const citations = archive.rows
      .filter(
        (r: { refused: boolean; error?: string }) => !r.refused && !r.error,
      )
      .flatMap((r: { pages?: number[]; source_page: number }) =>
        (r.pages ?? []).map((p) => p != null && p === r.source_page),
      );
    await expect(page.getByTestId("D-Citation precision")).toContainText(
      `${citations.filter(Boolean).length} of ${citations.length}`,
    );
    const audit = JSON.parse(
      readFileSync("../evaluation/cells/apple.json", "utf8"),
    );
    await expect(page.getByTestId("D-Cell precision")).toContainText(
      audit["v2-D"].precision.replace("/", " of "),
    );
    await page.getByLabel("Question set").selectOption("original");
    if (mock) await expect(page.getByText("Precomputed results")).toBeVisible();
    const dir = "../evaluation/results";
    const files = readdirSync(dir).sort().reverse();
    for (const system of ["A-extractive", "B-extractive", "C", "D"]) {
      const filename = files.find((f) => f.endsWith("-" + system + ".json"))!;
      const data = JSON.parse(readFileSync(dir + "/" + filename, "utf8"));
      const rows: Row[] = data.rows;
      const numeric = rows.filter((r) => r.expected_value !== null);
      const hits = numeric.filter((r) => r.correct).length;
      const accuracy = `${hits} of ${numeric.length} (${((100 * hits) / numeric.length).toFixed(1)}%)`;
      const saved = snapshot.find((r) => r.system === system)!;
      await systemsTab.click();
      await expect(page.getByTestId(system + "-Numerical accuracy")).toHaveText(
        mock ? saved.metrics["Numerical accuracy"] : accuracy,
      );
      await detailsTab.click();
      const engineLabel: Record<string, string> = {
        "A-extractive": "Plain extractive",
        "B-extractive": "Table extractive",
        C: "Unverified",
        D: "FinProof",
      };
      const engineTab = page.locator(".runPicker button", {
        hasText: engineLabel[system] ?? system,
      });
      if ((await engineTab.count()) > 0) await engineTab.first().click();
      const details = page
        .locator("details.missDetails")
        .filter({ hasText: new RegExp("^" + system + " ·") });
      await expect(details).toBeVisible();
      await expect(details).toContainText(
        mock ? saved.timestamp : data.timestamp,
      );
      await expect(details.locator("article")).toHaveCount(
        mock ? saved.misses.length : rows.filter((r) => !r.correct).length,
      );
      if (!mock) {
        await categoryTab.click();
        for (const category of new Set(rows.map((r) => r.category))) {
          const subset = rows.filter((r) => r.category === category);
          const hits = subset.filter((r) => r.correct).length;
          const cell = page.getByTestId(system + "-" + category);
          await expect(cell).toHaveText(`${hits}/${subset.length}`);
          await expect(cell).toHaveAttribute(
            "title",
            new RegExp(`${hits} of ${subset.length} \\(`),
          );
        }
      }
    }
    await page.evaluate(async () => {
      await document.fonts.ready;
      window.scrollTo(0, 0);
    });
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBe(width);
    if (!mock)
      await page.screenshot({
        path: `test-results/legacy/benchmark-${width}.png`,
      });
  });
}
test("Empty and failed results never display scores", async ({ page }) => {
  test.skip(mock, "Live route interception");
  await page.route("**/benchmark/results", (route) =>
    route.fulfill({ json: [] }),
  );
  await page.goto("/benchmark");
  await page.getByLabel("Question set").selectOption("original");
  await page
    .getByRole("navigation", { name: "Benchmark views" })
    .getByRole("button", { name: /System comparison|Systems/ })
    .click();
  await expect(page.getByText("Not yet run")).toBeVisible();
  await page.route("**/benchmark/run", (route) =>
    route.fulfill({ status: 429, json: { message: "Wait one minute." } }),
  );
  await page.getByText("Run benchmark").click();
  await expect(page.locator(".lab").getByRole("alert")).toContainText(
    "Wait one minute.",
  );
  await expect(page.getByRole("table")).toHaveCount(0);
});
