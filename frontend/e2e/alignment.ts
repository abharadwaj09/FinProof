import { expect, type Page } from "@playwright/test";
export async function aligned(page: Page, target: string) {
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
