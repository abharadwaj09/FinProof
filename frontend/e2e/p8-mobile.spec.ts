import { expect, test, type Page } from "@playwright/test";

async function clippedBenchmarkText(page: Page) {
  return page.locator(".lab").evaluate((lab) => {
    const walker = document.createTreeWalker(lab, NodeFilter.SHOW_TEXT);
    const range = document.createRange();
    const clipped = new Set<string>();
    const clips = /^(auto|clip|hidden|scroll)$/;
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const text = node.textContent?.trim().replace(/\s+/g, " ");
      const parent = node.parentElement;
      if (!parent || !text || parent.closest("select, script, style")) continue;
      if (parent.closest("details:not([open])") && !parent.closest("summary"))
        continue;
      range.selectNodeContents(node);
      for (const rect of range.getClientRects()) {
        if (!rect.width || !rect.height) continue;
        if (rect.left < -1 || rect.right > innerWidth + 1) clipped.add(text);
        for (let el: HTMLElement | null = parent; el; el = el.parentElement) {
          if (el === document.body || el === document.documentElement) break;
          const style = getComputedStyle(el);
          const box = el.getBoundingClientRect();
          const left = box.left + el.clientLeft;
          const top = box.top + el.clientTop;
          if (
            (clips.test(style.overflowX) &&
              (rect.left < left - 1 ||
                rect.right > left + el.clientWidth + 1)) ||
            (clips.test(style.overflowY) &&
              (rect.top < top - 1 || rect.bottom > top + el.clientHeight + 1))
          ) {
            clipped.add(text);
          }
        }
      }
    }
    const select = lab.querySelector("select");
    if (select?.selectedOptions[0]) {
      const style = getComputedStyle(select);
      const ctx = document.createElement("canvas").getContext("2d")!;
      ctx.font = [style.fontWeight, style.fontSize, style.fontFamily].join(" ");
      const text = select.selectedOptions[0].text;
      const available =
        select.clientWidth -
        parseFloat(style.paddingLeft) -
        parseFloat(style.paddingRight) -
        (style.appearance === "none" ? 0 : 16);
      if (ctx.measureText(text).width > available + 1) clipped.add(text);
    }
    return [...clipped];
  });
}

for (const width of [320, 375, 390]) {
  for (const colorScheme of ["light", "dark"] as const) {
    test(
      "Benchmark text does not clip at " + width + "px in " + colorScheme,
      async ({ page }) => {
        await page.setViewportSize({ width, height: 844 });
        await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
        await page.goto("/benchmark");
        const picker = page.getByLabel("Question set");
        for (const version of ["v2", "v1", "original"]) {
          await picker.selectOption(version);
          await expect(page.locator(".labBlocks").first()).toBeVisible();
          await expect(page.getByTestId("D-Numerical accuracy")).toBeVisible();
          if (version === "v2") {
            await expect(
              page.getByTestId("D-Calculation correctness"),
            ).toHaveText(/^10 of 10/);
            await expect(page.getByTestId("D-Refusal precision")).toHaveText(
              /^13 of 15/,
            );
            await expect(page.getByTestId("D-Refusal recall")).toHaveText(
              /^13 of 13/,
            );
            await expect(page.getByTestId("D-Coverage")).toHaveText(
              /^22 of 37/,
            );
            await expect(page.getByTestId("D-Citation accuracy")).toHaveText(
              /^22 of 22/,
            );
            await expect(page.getByTestId("D-Median latency")).toHaveText(
              /^\d+\.\d{2} ms$/,
            );
          }
          const closed = page.locator(".lab details:not([open]) summary");
          while (await closed.count()) await closed.first().click();
          await page.evaluate(() => document.fonts.ready);
          expect(
            await page.evaluate(() => document.documentElement.scrollWidth),
            version,
          ).toBe(width);
          expect(await clippedBenchmarkText(page), version).toEqual([]);
          const opened = page.locator(".lab details[open] summary");
          while (await opened.count()) await opened.first().click();
        }
      },
    );
  }
}

test("Benchmark at 640px preserves the sticky system column and scroll cue", async ({
  page,
}) => {
  await page.setViewportSize({ width: 640, height: 844 });
  await page.goto("/benchmark");
  const table = page.getByRole("table", { name: "System comparison" });
  await page.getByLabel("Question set").selectOption("original");
  await expect(table).toBeVisible();
  await expect(
    page.getByText("Scroll for more columns →").first(),
  ).toBeVisible();
  const marker = table.getByRole("columnheader", { name: "System" });
  const before = await marker.boundingBox();
  expect(before).not.toBeNull();
  await table.evaluate((el) => {
    el.parentElement!.scrollLeft = el.scrollWidth;
  });
  const after = await marker.boundingBox();
  expect(after?.x).toBeCloseTo(before!.x);
});

test("375px bottom tabs clear the last line on Ask, Statements and Benchmark", async ({
  page,
}) => {
  await page.setViewportSize({ width: 375, height: 844 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/");
  await expect(
    page.getByRole("link", { name: "Upload an annual report" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Try the Apple sample" }).click();
  await expect(page.locator('meta[name="viewport"]')).toHaveAttribute(
    "content",
    /viewport-fit=cover/,
  );
  await page
    .getByText("What was operating margin in FY2026?", { exact: true })
    .click();
  await expect(page.locator(".inlineValue").first()).toHaveText("33.01%", {
    timeout: 45000,
  });
  const nav = page.getByRole("navigation", { name: "Workspace" });
  for (const label of ["Ask", "Statements", "Benchmark"]) {
    const link = nav.getByRole("link", { name: label });
    if (label !== "Ask") await link.click();
    await expect(link).toHaveAttribute("aria-current", "page");
    if (label === "Statements")
      await expect(
        page.getByText(
          "USD millions, except per-share amounts and shares (in thousands)",
          { exact: true },
        ),
      ).toBeVisible();
    if (label === "Benchmark")
      await expect(page.getByTestId("D-Numerical accuracy")).toBeVisible();
    for (const simulate of [null, 34]) {
      const m = await page.evaluate(async (simulate) => {
        const bar = document.querySelector(".mast nav")!;
        const footer = document.querySelector("footer p")!;
        const probe = document.createElement("div");
        probe.style.cssText =
          "position:fixed;visibility:hidden;padding-bottom:env(safe-area-inset-bottom, 0px)";
        document.body.append(probe);
        const inset =
          simulate ?? parseFloat(getComputedStyle(probe).paddingBottom);
        probe.remove();
        if (simulate !== null)
          document.documentElement.style.setProperty(
            "--mobile-safe-bottom",
            simulate + "px",
          );
        try {
          window.scrollTo(0, document.documentElement.scrollHeight);
          await new Promise<void>((done) =>
            requestAnimationFrame(() => requestAnimationFrame(() => done())),
          );
          const range = document.createRange();
          range.selectNodeContents(footer);
          const lastLine = Math.max(
            ...[...range.getClientRects()]
              .filter((r) => r.height && r.width)
              .map((r) => r.bottom),
          );
          const box = bar.getBoundingClientRect();
          return {
            inset,
            lastLine,
            clearance: box.top - lastLine,
            bottom: innerHeight - box.bottom,
            barHeight: box.height,
            navPadding: parseFloat(getComputedStyle(bar).paddingBottom),
            bodyPadding: parseFloat(
              getComputedStyle(document.body).paddingBottom,
            ),
            linksClearInset: [...bar.querySelectorAll("a")].every(
              (a) =>
                a.getBoundingClientRect().bottom <= innerHeight - inset + 1,
            ),
          };
        } finally {
          document.documentElement.style.removeProperty("--mobile-safe-bottom");
        }
      }, simulate);
      console.log(
        label,
        "inset",
        m.inset,
        "footer clearance",
        m.clearance,
        "px",
      );
      expect(m.navPadding, label).toBe(m.inset);
      expect(m.bodyPadding, label).toBeGreaterThanOrEqual(m.barHeight);
      expect(m.bottom, label).toBeCloseTo(0);
      expect(m.lastLine, label).toBeGreaterThan(0);
      expect(m.clearance, label).toBeGreaterThanOrEqual(0);
      expect(m.linksClearInset, label).toBe(true);
    }
  }
});
