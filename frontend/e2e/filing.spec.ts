import { expect, test } from "@playwright/test";
test("Ask requires a deliberate selection and never substitutes the sample for unreadable statements", async ({
  page,
}) => {
  test.skip(process.env.NEXT_PUBLIC_MOCK === "1", "Live library responses");
  let sampleRequests = 0;
  await page.route("**/documents/demo", (route) => {
    sampleRequests++;
    return route.abort();
  });
  await page.goto("/");
  await expect(
    page.getByRole("link", { name: "Upload an annual report" }),
  ).toBeVisible();
  await expect(page.getByRole("textbox")).toHaveCount(0);
  await page.route("**/documents", (route) =>
    route.fulfill({
      json: [
        {
          document_id: "letter",
          company: "Example",
          filename: "letter.pdf",
          page_count: 1,
          is_sample: false,
          status: "ready",
          has_facts: false,
        },
      ],
    }),
  );
  await page.getByRole("link", { name: "Upload an annual report" }).click();
  await expect(
    page.getByText(/couldn’t read any financial statement figures/),
  ).toBeVisible();
  await page
    .getByRole("button", { name: /letter.pdf/ })
    .filter({ hasText: "letter.pdf" })
    .click();
  await page.getByRole("link", { name: "Ask", exact: true }).click();
  await expect(page.getByText("No statement figures available")).toBeVisible();
  await expect(page.getByRole("textbox")).toHaveCount(0);
  expect(sampleRequests).toBe(0);
});
