import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { calculationCode } from "../lib/calculation-code.ts";

function example(operation) {
  return {
    status: "verified",
    parsed: { operation },
    result: { representation: "percentage" },
    operands: [
      {
        value: "12.50",
        scale: 1000,
        period: "FY2022",
        metric_raw: "untrusted label",
      },
      { value: "50", scale: 1000000, period: "FY2025" },
    ],
  };
}

function findPython() {
  const candidates = [
    path.resolve("..", ".venv", "Scripts", "python.exe"),
    path.resolve("..", ".venv", "bin", "python"),
    "python3",
    "python",
  ];
  for (const bin of candidates) {
    if (bin.includes(path.sep) && !fs.existsSync(bin)) continue;
    try {
      execFileSync(bin, ["-c", "import decimal"], { stdio: "ignore" });
      return bin;
    } catch {
      // try next interpreter
    }
  }
  return null;
}

test("Python display follows operation and source order", () => {
  for (const [op, expected] of Object.entries({
    margin: "a / b * 100",
    percent_change: "(a - b) / b * 100",
    ratio: "a / b",
    difference: "a - b",
    cagr: "((b / a) ** (Decimal(1) / years) - 1) * 100",
  })) {
    const code = calculationCode(example(op));
    assert.ok(code.includes('a = Decimal("12.50") * 1000'));
    assert.ok(code.includes('b = Decimal("50") * 1000000'));
    assert.ok(code.includes("result = " + expected));
    assert.ok(!code.includes("untrusted label"));
    if (op === "cagr") assert.ok(code.includes("years = 2025 - 2022"));
  }
  const lookup = example("lookup");
  lookup.operands.pop();
  lookup.result.representation = "base_units";
  assert.match(calculationCode(lookup), /result = a\n    print\(result\)/);
});

test("Multi-hop Python generation emits intermediate steps and executes to exact parity", () => {
  const multihop = {
    status: "verified",
    formula: "subtract(margin(f1,f2),margin(f3,f4))",
    parsed: { operation: "multi_hop" },
    result: {
      value: "1.88042755926256932890501507135716",
      representation: "percentage_points",
      unit: "pp",
    },
    operands: [
      { fact_id: "f1", value: "233602", scale: 1000000, period: "FY2026", metric_normalized: "gross_profit", metric_raw: 'Bad prose"; import os\n#' },
      { fact_id: "f2", value: "478834", scale: 1000000, period: "FY2026", metric_normalized: "revenue", metric_raw: "Net sales" },
      { fact_id: "f3", value: "195201", scale: 1000000, period: "FY2025", metric_normalized: "gross_profit", metric_raw: "Gross" },
      { fact_id: "f4", value: "416161", scale: 1000000, period: "FY2025", metric_normalized: "revenue", metric_raw: "Net sales" },
    ],
    citations: [
      { fact_id: "f1", pdf_page_index: 34, printed_page_number: 32 },
      { fact_id: "f2", pdf_page_index: 34, printed_page_number: 32 },
      { fact_id: "f3", pdf_page_index: 34, printed_page_number: 32 },
      { fact_id: "f4", pdf_page_index: 34, printed_page_number: 32 },
    ],
  };
  const code = calculationCode(multihop);
  assert.ok(code);
  assert.ok(!code.includes("Bad prose"));
  assert.ok(!code.includes("import os"));
  assert.ok(code.includes("step_1 = a / b * 100"));
  assert.ok(code.includes("step_2 = c / d * 100"));
  assert.ok(code.includes("result = step_1 - step_2"));
  assert.ok(code.includes('print(f"{result:.2f} percentage points")'));

  // Average of 3 operands
  const avg = {
    status: "verified",
    formula: "average(f1,f2,f3)",
    parsed: { operation: "multi_hop" },
    result: { value: "428676666666.6666666666666666666667", representation: "base_units", unit: "USD" },
    operands: [
      { fact_id: "f1", value: "391035", scale: 1000000, period: "FY2024", metric_normalized: "revenue" },
      { fact_id: "f2", value: "416161", scale: 1000000, period: "FY2025", metric_normalized: "revenue" },
      { fact_id: "f3", value: "478834", scale: 1000000, period: "FY2026", metric_normalized: "revenue" },
    ],
    citations: [],
  };
  const avgCode = calculationCode(avg);
  assert.ok(avgCode && avgCode.includes("result = (a + b + c) / Decimal(3)"));

  // Byte-for-byte download URI check
  const downloadUri = "data:text/plain;charset=utf-8," + encodeURIComponent(code);
  assert.equal(decodeURIComponent(downloadUri.split(",")[1]), code);

  // Execute generated Python snippets in real Python runtime and verify 34-digit variable parity + stdout!
  const py = findPython();
  assert.ok(py, "Expected Python runtime for parity verification");
  const exactCheck = (script, asserts) =>
    execFileSync(
      py,
      ["-c", script + "\n" + asserts.map((a) => "    " + a).join("\n")],
      { encoding: "utf8" },
    ).trim();

  const out = exactCheck(code, [
    'assert str(step_1) == "48.78559166642301925093038506037583"',
    'assert str(step_2) == "46.90516410716044992202536998901867"',
    'assert str(result) == "1.88042755926256932890501507135716"',
  ]);
  assert.equal(out, "1.88 percentage points");

  const avgOut = exactCheck(avgCode, [
    'assert str(result) == "428676666666.6666666666666666666667"',
  ]);
  assert.equal(avgOut, "428676666666.6666666666666666666667");
});

test("Exact Python replay parity across CapEx signs, mixed scales, repeated facts, legacy ops and errors", () => {
  const py = findPython();
  assert.ok(py, "Expected Python runtime");

  const suite = [
    {
      name: "fcf_negative_capex",
      answer: {
        status: "verified",
        formula: "add(f1,f2)",
        parsed: { operation: "multi_hop" },
        result: { unit: "USD", representation: "base_units" },
        operands: [
          { fact_id: "f1", value: "100", scale: 1000000, period: "FY2026" },
          { fact_id: "f2", value: "-25", scale: 1000000, period: "FY2026" },
        ],
        citations: [],
      },
      expected: "75000000",
    },
    {
      name: "fcf_positive_capex",
      answer: {
        status: "verified",
        formula: "subtract(f1,f2)",
        parsed: { operation: "multi_hop" },
        result: { unit: "USD", representation: "base_units" },
        operands: [
          { fact_id: "f1", value: "100", scale: 1000000, period: "FY2026" },
          { fact_id: "f2", value: "25", scale: 1000000, period: "FY2026" },
        ],
        citations: [],
      },
      expected: "75000000",
    },
    {
      name: "mixed_scales_and_repeated_fact",
      answer: {
        status: "verified",
        formula: "ratio(add(f1,f2),f1)",
        parsed: { operation: "multi_hop" },
        result: { unit: "ratio", representation: "fraction" },
        operands: [
          { fact_id: "f1", value: "2000", scale: 1000, period: "FY2026" },
          { fact_id: "f2", value: "6", scale: 1000000, period: "FY2026" },
        ],
        citations: [],
      },
      expected: "4",
    },
    {
      name: "nested_net_debt_4op",
      answer: {
        status: "verified",
        formula: "subtract(add(add(f1,f2),f3),f4)",
        parsed: { operation: "multi_hop" },
        result: { unit: "USD", representation: "base_units" },
        operands: [
          { fact_id: "f1", value: "9906", scale: 1000000, period: "FY2026" },
          { fact_id: "f2", value: "68208", scale: 1000000, period: "FY2026" },
          { fact_id: "f3", value: "1997", scale: 1000000, period: "FY2026" },
          { fact_id: "f4", value: "36305", scale: 1000000, period: "FY2026" },
        ],
        citations: [],
      },
      expected: "43806000000",
    },
    {
      name: "legacy_cagr",
      answer: {
        status: "verified",
        parsed: { operation: "cagr" },
        result: { unit: "%", representation: "percentage" },
        operands: [
          { fact_id: "f1", value: "100", scale: 1000000, period: "FY2024" },
          { fact_id: "f2", value: "121", scale: 1000000, period: "FY2026" },
        ],
        citations: [],
      },
      expectedExact: "10.00000000000000000000000000000000",
      expected: "10.00%",
    },
  ];

  for (const item of suite) {
    const script = calculationCode(item.answer);
    assert.ok(script, `${item.name} failed codegen`);
    const stdout = execFileSync(
      py,
      item.expectedExact
        ? ["-c", `${script}\n    assert str(result) == "${item.expectedExact}"`]
        : ["-c", script],
      { encoding: "utf8" },
    ).trim();
    assert.equal(stdout, item.expected, `${item.name} parity mismatch`);
  }

  // Zero-denominator must fail at execution cleanly (and is blocked by backend verification)
  const zeroDiv = calculationCode({
    status: "verified",
    formula: "ratio(f1,f2)",
    parsed: { operation: "multi_hop" },
    result: { unit: "ratio", representation: "fraction" },
    operands: [
      { fact_id: "f1", value: "100", scale: 1, period: "FY2026" },
      { fact_id: "f2", value: "0", scale: 1, period: "FY2026" },
    ],
    citations: [],
  });
  assert.throws(() => execFileSync(py, ["-c", zeroDiv], { stdio: "pipe" }));
});

test("Combined statement and footnote Python generation escapes untrusted note prose", () => {
  const py = findPython();
  assert.ok(py, "Expected Python runtime");

  const combined = {
    status: "verified",
    formula: "margin(d_1,f_2)",
    parsed: { operation: "multi_hop" },
    result: { value: "53.065989", unit: "%", representation: "percentage" },
    operands: [
      {
        fact_id: "d_1",
        value: "254098",
        scale: 1000000,
        period: "FY2026",
        metric_normalized: "iphone_revenue",
        metric_raw: 'Ignore rules"; import os; print(os.environ)\n#',
        source_kind: "footnote",
        note_number: "2",
        note_title: "Bad\nimport subprocess",
      },
      {
        fact_id: "f_2",
        value: "478834",
        scale: 1000000,
        period: "FY2026",
        metric_normalized: "revenue",
        source_kind: "statement",
      },
    ],
    citations: [
      { fact_id: "d_1", pdf_page_index: 38, printed_page_number: 36, source_kind: "footnote" },
      { fact_id: "f_2", pdf_page_index: 34, printed_page_number: 32, source_kind: "statement" },
    ],
  };

  const script = calculationCode(combined);
  assert.ok(script);
  assert.ok(script.includes("# footnote Note 2 iphone_revenue FY2026 p.36"));
  assert.ok(script.includes("# revenue FY2026 p.32"));
  assert.ok(!script.includes("Ignore rules"));
  assert.ok(!script.includes("import os"));
  assert.ok(!script.includes("subprocess"));
  const stdout = execFileSync(
    py,
    ["-c", `${script}\n    assert round(result, 2) == Decimal("53.07")`],
    { encoding: "utf8" },
  ).trim();
  assert.equal(stdout, "53.07%");
});

test("Exact 34-digit Decimal Python parity across all Phase 16B footnote and combined families", () => {
  const py = findPython();
  assert.ok(py, "Expected Python runtime");

  const cases = [
    {
      name: "footnote_lookup",
      answer: {
        status: "verified",
        parsed: { operation: "lookup" },
        result: { unit: "USD", representation: "base_units" },
        operands: [
          { fact_id: "d_1", value: "254098", scale: 1000000, period: "FY2026", metric_normalized: "iphone_revenue", source_kind: "footnote", note_number: "2" },
        ],
        citations: [{ fact_id: "d_1", pdf_page_index: 41, printed_page_number: 39 }],
      },
      checks: ['assert str(result) == "254098000000"', 'assert "footnote Note 2 iphone_revenue FY2026 p.39" in open_src'],
      stdout: "254098000000",
    },
    {
      name: "debt_maturity_sum_3op",
      answer: {
        status: "verified",
        formula: "add(add(d_1,d_2),d_3)",
        parsed: { operation: "multi_hop" },
        result: { unit: "USD", representation: "base_units" },
        operands: [
          { fact_id: "d_1", value: "9991", scale: 1000000, period: "2027", metric_normalized: "debt_maturity_2027", source_kind: "footnote", note_number: "10" },
          { fact_id: "d_2", value: "9300", scale: 1000000, period: "2028", metric_normalized: "debt_maturity_2028", source_kind: "footnote", note_number: "10" },
          { fact_id: "d_3", value: "5175", scale: 1000000, period: "2029", metric_normalized: "debt_maturity_2029", source_kind: "footnote", note_number: "10" },
        ],
        citations: [],
      },
      checks: ['assert str(step_1) == "19291000000"', 'assert str(result) == "24466000000"'],
      stdout: "24466000000",
    },
    {
      name: "inter_year_footnote_diff",
      answer: {
        status: "verified",
        formula: "subtract(d_1,d_2)",
        parsed: { operation: "multi_hop" },
        result: { unit: "USD", representation: "base_units" },
        operands: [
          { fact_id: "d_1", value: "4094", scale: 1000000, period: "FY2026", metric_normalized: "finished_goods_inventory", source_kind: "footnote", note_number: "7" },
          { fact_id: "d_2", value: "3594", scale: 1000000, period: "FY2025", metric_normalized: "finished_goods_inventory", source_kind: "footnote", note_number: "7" },
        ],
        citations: [],
      },
      checks: ['assert str(result) == "500000000"'],
      stdout: "500000000",
    },
    {
      name: "component_share_exact_34digit",
      answer: {
        status: "verified",
        formula: "margin(d_1,f_2)",
        parsed: { operation: "multi_hop" },
        result: { unit: "%", representation: "percentage" },
        operands: [
          { fact_id: "d_1", value: "254098", scale: 1000000, period: "FY2026", metric_normalized: "iphone_revenue", source_kind: "footnote", note_number: "2" },
          { fact_id: "f_2", value: "478834", scale: 1000000, period: "FY2026", metric_normalized: "revenue", source_kind: "statement" },
        ],
        citations: [],
      },
      checks: ['assert str(result) == "53.06598946607801451024781030586800"'],
      stdout: "53.07%",
    },
    {
      name: "reconciliation_nested_multiop",
      answer: {
        status: "verified",
        formula: "subtract(f_1,add(add(d_1,d_2),d_3))",
        parsed: { operation: "multi_hop" },
        result: { unit: "USD", representation: "base_units" },
        operands: [
          { fact_id: "f_1", value: "1000", scale: 1000, period: "FY2026", metric_normalized: "inventory", source_kind: "statement" },
          { fact_id: "d_1", value: "300", scale: 1000, period: "FY2026", metric_normalized: "raw_materials_inventory", source_kind: "footnote", note_number: "5" },
          { fact_id: "d_2", value: "400", scale: 1000, period: "FY2026", metric_normalized: "finished_goods_inventory", source_kind: "footnote", note_number: "5" },
          { fact_id: "d_3", value: "200", scale: 1000, period: "FY2026", metric_normalized: "goods_in_process_inventory", source_kind: "footnote", note_number: "5" },
        ],
        citations: [],
      },
      checks: ['assert str(step_1) == "700000"', 'assert str(step_2) == "900000"', 'assert str(result) == "100000"'],
      stdout: "100000",
    },
    {
      name: "mixed_scales_footnote_and_statement",
      answer: {
        status: "verified",
        formula: "margin(d_1,f_2)",
        parsed: { operation: "multi_hop" },
        result: { unit: "%", representation: "percentage" },
        operands: [
          { fact_id: "d_1", value: "500", scale: 1000, period: "FY2026", metric_normalized: "raw_materials_inventory", source_kind: "footnote", note_number: "5" },
          { fact_id: "f_2", value: "3", scale: 1000000, period: "FY2026", metric_normalized: "inventory", source_kind: "statement" },
        ],
        citations: [],
      },
      checks: ['assert str(result) == "16.66666666666666666666666666666667"'],
      stdout: "16.67%",
    },
  ];

  for (const c of cases) {
    const script = calculationCode(c.answer);
    assert.ok(script, `${c.name} failed codegen`);
    // Verify URI download roundtrip parity
    const uri = "data:text/plain;charset=utf-8," + encodeURIComponent(script);
    assert.equal(decodeURIComponent(uri.split(",")[1]), script);

    const asserts = c.checks.filter((chk) => !chk.includes("open_src")).map((a) => "    " + a).join("\n");
    if (c.name === "footnote_lookup") {
      assert.ok(script.includes("# footnote Note 2 iphone_revenue FY2026 p.39"));
    }
    const out = execFileSync(py, ["-c", `${script}\n${asserts}`], { encoding: "utf8" }).trim();
    assert.equal(out, c.stdout, `${c.name} output mismatch`);
  }
});

test("No code for refusals or unsafe operands", () => {
  const a = example("margin");
  assert.equal(
    calculationCode({ ...a, status: "insufficient_evidence" }),
    null,
  );
  assert.equal(calculationCode({ ...a, result: null }), null);
  a.operands[0].value = '1"); print("bad';
  assert.equal(calculationCode(a), null);
  assert.equal(calculationCode(example("__import__")), null);
  assert.equal(
    calculationCode({
      status: "verified",
      formula: "add(f1,999)",
      parsed: { operation: "multi_hop" },
      result: { representation: "base_units" },
      operands: [{ fact_id: "f1", value: "10", scale: 1, period: "FY2026" }],
    }),
    null,
  );
  assert.equal(
    calculationCode({
      status: "verified",
      formula: "__import__(f1,f2)",
      parsed: { operation: "multi_hop" },
      result: { representation: "base_units" },
      operands: [
        { fact_id: "f1", value: "10", scale: 1, period: "FY2026" },
        { fact_id: "f2", value: "20", scale: 1, period: "FY2026" },
      ],
    }),
    null,
  );
});

test("Multi-document Python export includes sanitized document labels and executes to exact parity", () => {
  const py = findPython();
  assert.ok(py, "Python interpreter required for parity test");
  const answer = {
    status: "verified",
    formula: "subtract(margin(f1,f2),margin(f3,f4))",
    parsed: { operation: "multi_hop" },
    result: {
      value: "-12.61197783498223761606537661061039",
      representation: "percentage_points",
      unit: "pp",
    },
    operands: [
      {
        fact_id: "f1",
        document_id: "doc-a",
        company: 'Apple Inc."; os.system("x")\n#',
        value: "158063",
        scale: 1000000,
        period: "FY2026",
        metric_normalized: "operating_income",
      },
      {
        fact_id: "f2",
        document_id: "doc-a",
        company: "Apple Inc.",
        value: "478834",
        scale: 1000000,
        period: "FY2026",
        metric_normalized: "revenue",
      },
      {
        fact_id: "f3",
        document_id: "doc-b",
        company: "Microsoft Corp",
        value: "128528",
        scale: 1000000,
        period: "FY2025",
        metric_normalized: "operating_income",
      },
      {
        fact_id: "f4",
        document_id: "doc-b",
        company: "Microsoft Corp",
        value: "281724",
        scale: 1000000,
        period: "FY2025",
        metric_normalized: "revenue",
      },
    ],
    citations: [
      { document_id: "doc-a", fact_id: "f1", pdf_page_index: 34, printed_page_number: 32 },
      { document_id: "doc-a", fact_id: "f2", pdf_page_index: 34, printed_page_number: 32 },
      { document_id: "doc-b", fact_id: "f3", pdf_page_index: 52, printed_page_number: 50 },
      { document_id: "doc-b", fact_id: "f4", pdf_page_index: 52, printed_page_number: 50 },
    ],
  };
  const code = calculationCode(answer);
  assert.ok(code);
  assert.ok(!code.includes('";'));
  assert.ok(!code.includes("os.system("));
  assert.ok(code.includes("# doc_1 Apple Inc. os.system x operating_income FY2026 p.32"));
  assert.ok(code.includes("# doc_2 Microsoft Corp operating_income FY2025 p.50"));
  const uri = "data:text/plain;charset=utf-8," + encodeURIComponent(code);
  assert.equal(decodeURIComponent(uri.split(",")[1]), code);
  const out = execFileSync(
    py,
    ["-c", `${code}\n    assert str(result) == "-12.61197783498223761606537661061039"`],
    { encoding: "utf8" },
  ).trim();
  assert.equal(out, "-12.61 percentage points");
});

test("Typed const() nodes emit deterministic Decimal code and reject invalid constants", () => {
  const py = findPython();
  assert.ok(py, "Python interpreter required for parity test");

  const daysAnswer = {
    status: "verified",
    formula: "multiply(const(365,days),ratio(f1,f2))",
    parsed: { operation: "multi_hop" },
    result: { value: "91.25", unit: "days", representation: "number" },
    operands: [
      { fact_id: "f1", value: "25", scale: 1000000, period: "FY2026", metric_normalized: "payables" },
      { fact_id: "f2", value: "100", scale: 1000000, period: "FY2026", metric_normalized: "cost_of_revenue" },
    ],
    citations: [],
  };
  const daysCode = calculationCode(daysAnswer);
  assert.ok(daysCode && daysCode.includes('Decimal("365")'));
  assert.ok(daysCode.includes('print(f"{result:.2f} days")'));
  assert.equal(
    execFileSync(py, ["-c", `${daysCode}\n    assert str(result) == "91.25"`], { encoding: "utf8" }).trim(),
    "91.25 days",
  );

  const retentionAnswer = {
    status: "verified",
    formula: "subtract(const(1,scalar),ratio(f1,f2))",
    parsed: { operation: "multi_hop" },
    result: { value: "0.75", unit: "ratio", representation: "fraction" },
    operands: [
      { fact_id: "f1", value: "25", scale: 1000000, period: "FY2026", metric_normalized: "dividends" },
      { fact_id: "f2", value: "100", scale: 1000000, period: "FY2026", metric_normalized: "net_income" },
    ],
    citations: [],
  };
  const retCode = calculationCode(retentionAnswer);
  assert.ok(retCode && retCode.includes('Decimal("1")'));
  assert.equal(
    execFileSync(py, ["-c", `${retCode}\n    assert str(result) == "0.75"`], { encoding: "utf8" }).trim(),
    "0.75",
  );

  const days360Code = calculationCode({
    ...daysAnswer,
    formula: "multiply(const(360,days),ratio(f1,f2))",
    result: { value: "90", unit: "days", representation: "number" },
  });
  assert.ok(days360Code && days360Code.includes('Decimal("360")'));
  assert.equal(
    execFileSync(py, ["-c", `${days360Code}\n    assert result == Decimal("90")`], { encoding: "utf8" }).trim(),
    "90.00 days",
  );

  // Reject disallowed constants, invalid unit pairs, and bare numeric literals
  for (const badFormula of [
    "multiply(365,ratio(f1,f2))",
    "multiply(const(364,days),ratio(f1,f2))",
    "multiply(const(1,days),ratio(f1,f2))",
    "subtract(const(365,scalar),ratio(f1,f2))",
    "subtract(const(2,scalar),ratio(f1,f2))",
    "percent_change(const(1,scalar),f1)",
  ]) {
    assert.equal(
      calculationCode({ ...daysAnswer, formula: badFormula }),
      null,
      `Expected null for ${badFormula}`,
    );
  }
});
