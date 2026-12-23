import { createRequire } from "node:module";
const { chromium } = createRequire(process.cwd() + "/package.json")(
  "playwright",
);
import lighthouse from "lighthouse";
import { writeFile } from "node:fs/promises";
const port = 9327;
const context = await chromium.launchPersistentContext("", {
  executablePath: "/usr/bin/chromium",
  headless: true,
  args: [
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--remote-debugging-port=" + port,
  ],
});
try {
  const page = context.pages()[0];
  const base = "http://localhost:3000";
  await page.goto(base + "/library");
  await page.getByText("Try the Apple sample").click();
  await page.getByText("Ready", { exact: true }).waitFor({ timeout: 45000 });
  await page.goto(base + "/statements");
  await page.locator('tr[data-metric="revenue"]').waitFor();
  const { lhr } = await lighthouse(base + "/statements", {
    port,
    disableStorageReset: true,
    onlyCategories: ["accessibility", "best-practices", "performance"],
    output: "json",
    logLevel: "error",
  });
  console.log(lhr.finalDisplayedUrl, lhr.lighthouseVersion);
  console.log(Object.values(lhr.categories).map((c) => [c.title, c.score]));
  console.log(
    Object.values(lhr.categories)
      .slice(1)
      .flatMap((c) =>
        c.auditRefs
          .filter((ref) => lhr.audits[ref.id].score === 0)
          .map((ref) => ref.id),
      ),
  );
  for (const metric of [
    "largest-contentful-paint",
    "total-blocking-time",
    "cumulative-layout-shift",
  ])
    console.log(metric, lhr.audits[metric].displayValue);
  await writeFile("/tmp/statements-lh.json", JSON.stringify(lhr));
  await writeFile(
    "/tmp/statement-final.jpg",
    Buffer.from(
      lhr.audits["final-screenshot"].details.data.split(",")[1],
      "base64",
    ),
  );
} finally {
  await context.close();
}
