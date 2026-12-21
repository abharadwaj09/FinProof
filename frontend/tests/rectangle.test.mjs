import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { getDocument } from "pdfjs-dist/legacy/build/pdf.mjs";
import { rectangle } from "../lib/rectangle.ts";
import records from "../../docs/apple_questions.json" with { type: "json" };
const cite = records.find(
  (r) => r.response.operands[0].metric_normalized === "total_assets",
).response.citations[0];
const pdf = await getDocument({
  data: new Uint8Array(readFileSync("../datasets/reports/apple-10k.pdf")),
}).promise;
const page = await pdf.getPage(cite.pdf_page_index + 1);
for (const scale of [0.75, 1, 2])
  test("Apple 404,548 at " + scale, () => {
    assert.equal(page.pageNumber, 37);
    assert.equal(cite.printed_page_number, 34);
    const rect = rectangle(cite.bbox, page.getViewport({ scale }));
    for (const [value, expected] of [
      [rect.left, 436.7249755859375],
      [rect.top, 334.2532958984375],
      [rect.width, 72.36508560180664],
      [rect.height, 14.04775268654275],
    ])
      assert.ok(Math.abs(value - expected * scale) < 0.0001);
  });
for (const [rotation, left, top] of [
  [0, 10, 20],
  [90, 760, 10],
  [180, 570, 760],
  [270, 20, 570],
]) {
  test("Offset crop rotated " + rotation, () => {
    const Viewport = page.getViewport({ scale: 1 }).constructor;
    const viewport = new Viewport({
      viewBox: [30, 40, 630, 840],
      scale: 2,
      rotation,
      userUnit: 1,
    });
    assert.deepEqual(rectangle([10, 20, 30, 40], viewport), {
      left: left * 2,
      top: top * 2,
      width: 40,
      height: 40,
    });
  });
}
await pdf.destroy();
