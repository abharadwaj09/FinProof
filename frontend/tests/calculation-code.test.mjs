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
    result: { value: "1.88042755926256932890501507135716", representation: "percentage" },
    operands: [
      { fact_id: "f1", value: "233602", scale: 1000000, period: "FY2026", metric_normalized: "gross_profit", metric_raw: "Bad prose" },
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
  assert.ok(code.includes("step_1 = a / b * 100"));
  assert.ok(code.includes("step_2 = c / d * 100"));
  assert.ok(code.includes("result = step_1 - step_2"));

  // Average of 3 operands
  const avg = {
    status: "verified",
    formula: "average(f1,f2,f3)",
    parsed: { operation: "multi_hop" },
    result: { value: "428676666666.6666666666666666666667", representation: "base_units" },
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

  // Execute generated Python snippets in real Python runtime and verify parity!
  const py = findPython();
  assert.ok(py, "Expected Python runtime for parity verification");
  const out = execFileSync(py, ["-c", code], { encoding: "utf8" }).trim();
  assert.equal(out, "1.88%");
  const avgOut = execFileSync(py, ["-c", avgCode], { encoding: "utf8" }).trim();
  assert.equal(avgOut, "428676666666.6666666666666666666667");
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
