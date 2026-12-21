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
