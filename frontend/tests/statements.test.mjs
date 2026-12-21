import { test } from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { ESLint } from "eslint";
import { StatementRow } from "../components/statements/figures.tsx";
import fixture from "../../docs/apple_statements.json" with { type: "json" };

const lines = fixture.data.statements.flatMap((s) =>
  s.sections.flatMap((sec) => sec.rows),
);
function render(metric) {
  const line = lines.find((r) => r.metric === metric);
  return renderToStaticMarkup(
    createElement(StatementRow, {
      line,
      years: fixture.data.periods,
      results: new Map(fixture.results.map((r) => [r.formula, r])),
      choose: () => {},
    }),
  );
}
test("missing balance year is explicit and non-clickable", () => {
  const html = render("total_assets");
  assert.match(
    html,
    /<td data-year="FY2024"><span class="absent">Not presented<\/span><\/td>/,
  );
  assert.match(html, /404,548/);
  assert.match(html, /12.61%/);
});
test("unmapped Other retains printed values and a label", () => {
  const html = render(null);
  assert.match(html, /Other<small>Unmapped/);
  assert.match(html, /568/);
  assert.match(html, /Insufficient evidence/);
});
test("dash, per share, share count and sign changes", () => {
  assert.match(render("term_debt_issuance_net"), />—<\/button>/);
  assert.match(render("retained_earnings"), /\(14,264\).*n\/a/);
  assert.match(render("eps_diluted"), /USD per share.*8.98/);
  assert.doesNotMatch(render("eps_diluted"), /million/);
  assert.match(render("shares_basic"), /Shares \(thousands\)/);
});
test("Statements lint rejects local percentages and sums", async () => {
  const eslint = new ESLint();
  for (const filePath of [
    "app/statements/page.tsx",
    "components/statements/charts.tsx",
  ]) {
    for (const text of [
      "const change=(a-b)/b*100",
      "const total=a+b",
      "const total=items.reduce(sum)",
    ]) {
      const [result] = await eslint.lintText(text, { filePath });
      assert.ok(
        result.messages.some((m) => m.ruleId === "no-restricted-syntax"),
      );
    }
  }
});
