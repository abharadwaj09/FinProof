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
  const notice = page.getByRole("heading", { name: "Connecting to FinProof" });
  await expect(notice).toBeVisible();
  await expect(page.getByRole("button", { name: "Open Apple’s 10-K" })).toBeVisible();
  await expect(notice).toBeHidden();
  expect(count).toBe(2);
});
test("readiness times out with an actionable message", async ({ page }) => {
  await page.clock.install();
  let available = false;
  await page.route("**/health/ready", (route) =>
    available
      ? route.fulfill({ json: { status: "ok" } })
      : route.fulfill({ status: 503, json: {} }),
  );
  await page.route("**/documents", (route) => route.fulfill({ json: [] }));
  await page.goto("/library");
  await expect(
    page.getByRole("heading", { name: "Connecting to FinProof" }),
  ).toBeVisible();
  await page.clock.fastForward(61000);
  await expect(
    page.getByRole("heading", { name: "Can’t connect to FinProof" }),
  ).toBeVisible();
  await expect(page.locator(".library [role=alert]")).toContainText(
    "did not respond within a minute",
  );
  available = true;
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("heading", { name: "My Reports" })).toBeVisible();
});
