import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import ts from "typescript";

function check(source) {
  const file = ts.createSourceFile(
    "lab.tsx",
    source,
    ts.ScriptTarget.Latest,
    true,
    ts.ScriptKind.TSX,
  );
  function visit(node) {
    if (ts.isNumericLiteral(node)) {
      // Array indexes, formatting precision, progress scale and icon dimensions.
      assert.ok(
        ["0", "1", "7", "16", "100"].includes(node.text),
        node.getText(),
      );
    }
    if (
      ts.isJsxText(node) ||
      ts.isStringLiteralLike(node) ||
      ts.isTemplateLiteralToken(node)
    ) {
      assert.doesNotMatch(
        node.text,
        /\d\s*(?:of\s+\d|\/\s*\d|%|ms\b)|^\s*\d+(?:\.\d+)?\s*$/i,
      );
    }
    ts.forEachChild(node, visit);
  }
  visit(file);
}
test("Benchmark figures must come from result files", () => {
  for (const file of readdirSync("app/benchmark", { recursive: true }).filter(
    (f) => /\.[jt]sx?$/.test(f),
  ))
    check(readFileSync("app/benchmark/" + file, "utf8"));
  for (const source of [
    "<td>22 of 24</td>",
    'const ratio="35/37"',
    "<td>91.7%</td>",
    "const hits=22",
    'const latency="3.2 ms"',
  ])
    assert.throws(() => check(source));
});

test("Citation precision counts individual references even on mixed-page answers", async () => {
  const { archivedMetrics } = await import("../lib/benchmark-metrics.ts");
  const row = {
    source_page: 12,
    pages: [12, 13],
    refused: false,
    latency_ms: 1,
  };
  const result = archivedMetrics(
    [row, { ...row, pages: [12] }, { ...row, refused: true }],
    "0/0",
  );
  assert.equal(result["Citation precision"], "2 of 3 (66.7%)");
  assert.equal(archivedMetrics([], "0/0")["Citation precision"], "n/a");
});
