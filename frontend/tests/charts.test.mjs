import { test } from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { Charts } from "../components/statements/charts.tsx";
import fixture from "../../docs/apple_statements.json" with { type: "json" };

function cell(metric, period, raw, usdMillions) {
  return {
    document_id: "doc-test",
    fact_id: `${metric}-${period}`,
    pdf_page_index: 1,
    printed_page_number: 1,
    bbox: [0, 0, 10, 10],
    metric_raw: metric,
    metric_normalized: metric,
    period,
    value: usdMillions,
    raw_text: raw,
    display: raw,
    scale: 1000000,
    currency: "USD",
    fact_type: "monetary",
    statement: "income",
    section: "Income",
    checks: [],
    verified: true,
    usd_millions: usdMillions,
  };
}

function makeSections(cells) {
  return [{ title: "Income", rows: [{ label: "Rows", cells }] }];
}

function renderCharts({ sections, years, results, margins }) {
  return renderToStaticMarkup(
    createElement(Charts, {
      kind: "income",
      sections,
      years,
      results,
      margins,
      choose: () => {},
    }),
  );
}

test("Microsoft FY2025: renders bar chart and insufficient-evidence margin message without zero substitution", () => {
  const sections = makeSections([
    cell("revenue", "FY2025", "281,724", "281724"),
    cell("net_income", "FY2025", "101,832", "101832"),
    cell("revenue", "FY2024", "245,122", "245122"),
    cell("net_income", "FY2024", "88,136", "88136"),
  ]);
  const html = renderCharts({
    sections,
    years: ["FY2025", "FY2024"],
    results: new Map(),
    margins: { FY2025: "m-2025", FY2024: "m-2024" },
  });
  assert.match(html, /Net sales &amp; net income/);
  assert.match(html, /Operating margin · percent/);
  assert.match(
    html,
    /Insufficient verified evidence to compute operating margin\./,
  );
  assert.match(html, /281,724/);
  assert.match(html, /101,832/);
  assert.doesNotMatch(html, /0\.00%/);
});

test("Apple FY2026 fixture: renders both bar chart and operating margin chart", () => {
  const income = fixture.data.statements[0];
  const cells = income.sections.flatMap((s) => s.rows.flatMap((r) => r.cells));
  const margins = Object.fromEntries(
    fixture.data.periods.map((y) => {
      const op = cells.find(
        (c) => c.metric_normalized === "operating_income" && c.period === y,
      );
      const rev = cells.find(
        (c) => c.metric_normalized === "revenue" && c.period === y,
      );
      const hit = fixture.results.find(
        (r) =>
          op &&
          rev &&
          r.formula.includes(op.fact_id) &&
          r.formula.includes(rev.fact_id),
      );
      return [y, hit?.formula ?? `margin-${y}`];
    }),
  );
  const html = renderCharts({
    sections: income.sections,
    years: fixture.data.periods,
    results: new Map(fixture.results.map((r) => [r.formula, r])),
    margins,
  });
  assert.match(html, /Net sales &amp; net income/);
  assert.match(html, /Operating margin · percent/);
  assert.doesNotMatch(
    html,
    /Insufficient verified evidence to compute operating margin\./,
  );
  assert.match(html, /478,834/);
  assert.match(html, /132,175/);
  assert.match(html, /33\.01%/);
});

test("Partial data: margin-only renders operating margin chart independently without bar chart", () => {
  const marginFormula = "operating_margin_FY2025";
  const html = renderCharts({
    sections: makeSections([cell("revenue", "FY2025", "100", "100")]),
    years: ["FY2025"],
    results: new Map([
      [
        marginFormula,
        {
          formula: marginFormula,
          result: { value: "25.00", unit: "%", result_type: "percent" },
          answer: "25.00%",
          status: "verified",
          operands: [],
        },
      ],
    ]),
    margins: { FY2025: marginFormula },
  });
  assert.doesNotMatch(html, /Net sales &amp; net income/);
  assert.match(html, /Operating margin · percent/);
  assert.doesNotMatch(
    html,
    /Insufficient verified evidence to compute operating margin\./,
  );
  assert.match(html, /25\.00%/);
});

test("Partial and ambiguous data: returns null when neither chart has unambiguous data", () => {
  const html = renderCharts({
    sections: makeSections([
      cell("revenue", "FY2025", "100", "100"),
      cell("revenue", "FY2025", "105", "105"),
      cell("net_income", "FY2025", "20", "20"),
    ]),
    years: ["FY2025"],
    results: new Map(),
    margins: { FY2025: "missing" },
  });
  assert.equal(html, "");
});

test("Partial multi-year data: missing net income year does not hide valid year or fabricate zero", () => {
  const html = renderCharts({
    sections: makeSections([
      cell("revenue", "FY2025", "200", "200"),
      cell("net_income", "FY2025", "50", "50"),
      cell("revenue", "FY2024", "180", "180"),
    ]),
    years: ["FY2025", "FY2024"],
    results: new Map(),
    margins: { FY2025: "m-2025", FY2024: "m-2024" },
  });
  assert.match(html, /Net sales &amp; net income/);
  assert.match(
    html,
    /Insufficient verified evidence to compute operating margin\./,
  );
  assert.match(html, /200/);
  assert.match(html, /50/);
  assert.doesNotMatch(html, />0<\/button>/);
});

test("Unverified cells and unverified operating margins are excluded from plotting", () => {
  const unverifiedRevenue = {
    ...cell("revenue", "FY2025", "281,724", "281724"),
    verified: false,
  };
  const verifiedIncome = cell("net_income", "FY2025", "101,832", "101832");
  const unverifiedMargin = {
    formula: "m-2025",
    result: { value: "45.62", unit: "%", result_type: "percent" },
    answer: "45.62%",
    status: "insufficient_evidence",
    operands: [],
  };
  // Both bar chart and margin chart have only unverified inputs -> returns null.
  const noneVerifiedHtml = renderCharts({
    sections: makeSections([unverifiedRevenue, verifiedIncome]),
    years: ["FY2025"],
    results: new Map([["m-2025", unverifiedMargin]]),
    margins: { FY2025: "m-2025" },
  });
  assert.equal(noneVerifiedHtml, "");

  // Verified bar cells + unverified margin -> bar chart renders, margin shows insufficient evidence.
  const barOnlyHtml = renderCharts({
    sections: makeSections([
      cell("revenue", "FY2025", "281,724", "281724"),
      verifiedIncome,
    ]),
    years: ["FY2025"],
    results: new Map([["m-2025", unverifiedMargin]]),
    margins: { FY2025: "m-2025" },
  });
  assert.match(barOnlyHtml, /Net sales &amp; net income/);
  assert.match(
    barOnlyHtml,
    /Insufficient verified evidence to compute operating margin\./,
  );
  assert.doesNotMatch(barOnlyHtml, /class="recharts-line/);
});
