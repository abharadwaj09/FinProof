import { test, expect } from "@playwright/test";
test.skip(
  process.env.NEXT_PUBLIC_MOCK === "1",
  "Recorded mode bypasses the backend",
);
test("cold start retries readiness before loading the library", async ({
  page,
}) => {
  let count = 0;
  await page.route("**/health/ready", (route) =>
    ++count === 1 ? route.fulfill({ status: 503, json: {} }) : route.continue(),
  );
  const response = await page.goto("/library");
  expect(response?.headers()["content-security-policy"]).toContain(
    "frame-ancestors 'none'",
  );
  expect(response?.headers()["x-content-type-options"]).toBe("nosniff");
  const notice = page.getByText(
    "The backend is waking up, this can take up to a minute",
  );
  await expect(notice).toBeVisible();
  await expect(page.getByText("Try the Apple sample")).toBeVisible();
  await expect(notice).toBeHidden();
  expect(count).toBe(2);
});
test("readiness times out with an actionable message", async ({ page }) => {
  await page.clock.install();
  await page.route("**/health/ready", (route) =>
    route.fulfill({ status: 503, json: {} }),
  );
  await page.goto("/library");
  await expect(page.locator(".wakeNotice")).toBeVisible();
  await page.clock.fastForward(61000);
  await expect(page.locator(".library").getByRole("alert")).toContainText(
    "did not respond within a minute",
  );
});
