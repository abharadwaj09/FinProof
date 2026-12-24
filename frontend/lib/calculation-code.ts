import type { Answer } from "./api";

// Display and download only. Keep all prose, PDF labels and program text out of Python.
export function calculationCode(answer: Answer): string | null {
  if (!answer.result || answer.status === "insufficient_evidence") return null;
  const op = answer.parsed.operation;
  const facts = answer.operands;
  if (facts.length !== (op === "lookup" ? 1 : 2)) return null;
  if (
    facts.some(
      (f) =>
        !/^-?\d+(?:\.\d+)?$/.test(f.value) ||
        !Number.isSafeInteger(f.scale) ||
        f.scale <= 0,
    )
  )
    return null;
  const lines = [
    "from decimal import Context, Decimal, ROUND_HALF_EVEN, localcontext",
    "",
    "with localcontext(Context(prec=34, rounding=ROUND_HALF_EVEN)):",
    ...facts.map(
      (f, i) => `    ${i ? "b" : "a"} = Decimal("${f.value}") * ${f.scale}`,
    ),
  ];
  let expression: string;
  switch (op) {
    case "lookup":
      expression = "a";
      break;
    case "margin":
      expression = "a / b * 100";
      break;
    case "percent_change":
      expression = "(a - b) / b * 100";
      break;
    case "difference":
      expression = "a - b";
      break;
    case "ratio":
      expression = "a / b";
      break;
    case "cagr": {
      const [start, end] = facts.map((f) => /^FY(\d{4})$/.exec(f.period)?.[1]);
      if (!start || !end || end <= start) return null;
      lines.push(`    years = ${end} - ${start}`);
      expression = "((b / a) ** (Decimal(1) / years) - 1) * 100";
      break;
    }
    default:
      return null;
  }
  lines.push(
    `    result = ${expression}`,
    answer.result.representation === "percentage"
      ? '    print(f"{result:.2f}%")'
      : "    print(result)",
  );
  return lines.join("\n");
}
