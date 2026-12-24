import { test } from "node:test";
import assert from "node:assert/strict";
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
});
