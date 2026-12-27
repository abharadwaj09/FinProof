import type { Answer } from "./api";

type ConstAstNode = { kind: "const"; value: "1" | "360" | "365"; unit: "scalar" | "days" };
type AstNode = string | ConstAstNode | { op: string; args: AstNode[] };

const ALLOWED_OPS = new Set([
  "add",
  "subtract",
  "multiply",
  "divide",
  "percent_change",
  "cagr",
  "average",
  "ratio",
  "margin",
]);

const ALLOWED_CONSTANTS = new Map<string, ConstAstNode>([
  ["1:scalar", { kind: "const", value: "1", unit: "scalar" }],
  ["360:days", { kind: "const", value: "360", unit: "days" }],
  ["365:days", { kind: "const", value: "365", unit: "days" }],
]);

function varName(index: number): string {
  return index < 26 ? String.fromCharCode(97 + index) : `f_${index + 1}`;
}

function parseFormula(program: string, knownIds: Set<string>): AstNode | null {
  if (!program || program.length > 4096) return null;
  const tokens = program.match(/[a-zA-Z0-9_-]+|[(),]|\s+/g);
  if (!tokens || tokens.join("") !== program) return null;
  const clean = tokens.filter((t) => !/^\s+$/.test(t));
  if (clean.length > 512) return null;
  let pos = 0;

  function expr(depth: number): AstNode | null {
    if (depth > 12 || pos >= clean.length) return null;
    const tok = clean[pos++];
    if (!tok || tok === "(" || tok === ")" || tok === ",") return null;
    if (clean[pos] !== "(") {
      if (/^\d+$/.test(tok) || !knownIds.has(tok)) return null;
      return tok;
    }
    if (tok === "const") {
      pos++;
      const valTok = clean[pos++];
      if (clean[pos++] !== ",") return null;
      const unitTok = clean[pos++];
      if (clean[pos++] !== ")") return null;
      if (!valTok || !unitTok) return null;
      return ALLOWED_CONSTANTS.get(`${valTok}:${unitTok}`) ?? null;
    }
    if (!ALLOWED_OPS.has(tok)) return null;
    pos++;
    const args: AstNode[] = [];
    const first = expr(depth + 1);
    if (!first) return null;
    args.push(first);
    while (clean[pos] === ",") {
      pos++;
      const next = expr(depth + 1);
      if (!next) return null;
      args.push(next);
    }
    if (clean[pos] !== ")") return null;
    pos++;
    if (args.length < 2 || (tok !== "average" && args.length !== 2)) {
      return null;
    }
    if ((tok === "cagr" || tok === "percent_change") && args.some((a) => typeof a !== "string")) {
      return null;
    }
    return { op: tok, args };
  }

  const root = expr(0);
  if (!root || typeof root === "string" || pos !== clean.length) return null;
  return root;
}

function emitExpr(
  node: AstNode,
  varByFact: Map<string, string>,
  periodByFact: Map<string, string>,
  lines: string[],
  stepState: { count: number },
  inlineRoot: boolean,
): string | null {
  if (typeof node === "string") {
    return varByFact.get(node) ?? null;
  }
  if (!("op" in node)) {
    return `Decimal("${node.value}")`;
  }
  const refs: string[] = [];
  for (const child of node.args) {
    const ref = emitExpr(child, varByFact, periodByFact, lines, stepState, false);
    if (!ref) return null;
    refs.push(ref);
  }

  let expr: string;
  switch (node.op) {
    case "add":
      expr = `${refs[0]} + ${refs[1]}`;
      break;
    case "subtract":
      expr = `${refs[0]} - ${refs[1]}`;
      break;
    case "multiply":
      expr = `${refs[0]} * ${refs[1]}`;
      break;
    case "divide":
    case "ratio":
      expr = `${refs[0]} / ${refs[1]}`;
      break;
    case "margin":
      expr = `${refs[0]} / ${refs[1]} * 100`;
      break;
    case "percent_change":
      expr = `(${refs[0]} - ${refs[1]}) / ${refs[1]} * 100`;
      break;
    case "average":
      expr = `(${refs.join(" + ")}) / Decimal(${refs.length})`;
      break;
    case "cagr": {
      const startId = node.args[0] as string;
      const endId = node.args[1] as string;
      const start = /^FY(\d{4})$/.exec(periodByFact.get(startId) ?? "")?.[1];
      const end = /^FY(\d{4})$/.exec(periodByFact.get(endId) ?? "")?.[1];
      if (!start || !end || Number(end) <= Number(start)) return null;
      lines.push(`    years = ${end} - ${start}`);
      expr = `((${refs[1]} / ${refs[0]}) ** (Decimal(1) / years) - 1) * 100`;
      break;
    }
    default:
      return null;
  }

  if (inlineRoot) {
    return expr;
  }
  stepState.count += 1;
  const stepVar = `step_${stepState.count}`;
  lines.push(`    ${stepVar} = ${expr}`);
  return stepVar;
}

// Display and download only. Keep all prose, PDF labels and program text out of Python.
export function calculationCode(answer: Answer): string | null {
  if (!answer.result || answer.status === "insufficient_evidence") return null;
  const op = answer.parsed.operation;
  const facts = answer.operands;
  if (facts.length === 0) return null;
  if (
    facts.some(
      (f) =>
        !/^-?\d+(?:\.\d+)?$/.test(f.value) ||
        !Number.isSafeInteger(f.scale) ||
        f.scale <= 0,
    )
  ) {
    return null;
  }

  const citationPage = new Map<string, number | null>();
  for (const c of answer.citations ?? []) {
    citationPage.set(c.fact_id, c.printed_page_number ?? c.pdf_page_index + 1);
  }

  const distinctDocs = new Map<string, number>();
  for (const f of facts) {
    if (f.document_id && !distinctDocs.has(f.document_id)) {
      distinctDocs.set(f.document_id, distinctDocs.size + 1);
    }
  }
  const multiDoc = distinctDocs.size > 1;

  const varByFact = new Map<string, string>();
  const periodByFact = new Map<string, string>();
  const factLines: string[] = [];
  for (let i = 0; i < facts.length; i++) {
    const f = facts[i];
    const name = varName(i);
    if (f.fact_id) {
      varByFact.set(f.fact_id, name);
      periodByFact.set(f.fact_id, f.period);
    }
    const metricSlug =
      f.metric_normalized && /^[a-z0-9_]+$/.test(f.metric_normalized)
        ? f.metric_normalized
        : null;
    const periodSlug = /^[A-Za-z0-9_-]{2,20}$/.test(f.period) ? f.period : null;
    const noteSlug =
      f.note_number && /^[A-Za-z0-9.]{1,12}$/.test(f.note_number)
        ? f.note_number
        : null;
    const docNum = f.document_id ? distinctDocs.get(f.document_id) : undefined;
    const safeCompany = f.company
      ? f.company
          .replace(/[^A-Za-z0-9 &.,-]+/g, " ")
          .replace(/\s+/g, " ")
          .trim()
          .slice(0, 32)
      : "";
    const docPrefix =
      multiDoc && docNum
        ? `doc_${docNum}${safeCompany ? ` ${safeCompany}` : ""}`
        : null;
    const isFootnote =
      f.source_kind === "footnote" ||
      (typeof f.fact_id === "string" && f.fact_id.startsWith("d_"));
    const rawPage = f.fact_id ? citationPage.get(f.fact_id) : null;
    const page =
      typeof rawPage === "number" && Number.isInteger(rawPage) && rawPage > 0
        ? rawPage
        : null;
    let comment = "";
    if (isFootnote) {
      const parts = [
        docPrefix,
        "footnote",
        noteSlug ? `Note ${noteSlug}` : null,
        metricSlug,
        periodSlug,
        page ? `p.${page}` : null,
      ].filter(Boolean);
      comment = `  # ${parts.join(" ")}`;
    } else if (multiDoc && metricSlug && periodSlug) {
      const parts = [
        docPrefix,
        metricSlug,
        periodSlug,
        page ? `p.${page}` : null,
      ].filter(Boolean);
      comment = `  # ${parts.join(" ")}`;
    } else if (op === "multi_hop" && metricSlug && periodSlug) {
      comment = `  # ${metricSlug} ${periodSlug}${page ? ` p.${page}` : ""}`;
    }
    factLines.push(`    ${name} = Decimal("${f.value}") * ${f.scale}${comment}`);
  }

  const lines = [
    "from decimal import Context, Decimal, ROUND_HALF_EVEN, localcontext",
    "",
    "with localcontext(Context(prec=34, rounding=ROUND_HALF_EVEN)):",
    ...factLines,
  ];

  let expression: string | null = null;
  if (op === "multi_hop" || facts.length > 2 || answer.formula?.includes("const(")) {
    if (!answer.formula) return null;
    const knownIds = new Set(varByFact.keys());
    const tree = parseFormula(answer.formula, knownIds);
    if (!tree) return null;
    const stepState = { count: 0 };
    expression = emitExpr(
      tree,
      varByFact,
      periodByFact,
      lines,
      stepState,
      true,
    );
    if (!expression) return null;
  } else {
    if (facts.length !== (op === "lookup" ? 1 : 2)) return null;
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
  }

  const isPercentagePoints =
    answer.result.representation === "percentage_points" ||
    answer.result.unit === "pp";
  const isDays = answer.result.unit === "days";
  lines.push(
    `    result = ${expression}`,
    isPercentagePoints
      ? '    print(f"{result:.2f} percentage points")'
      : isDays
        ? '    print(f"{result:.2f} days")'
        : answer.result.representation === "percentage"
          ? '    print(f"{result:.2f}%")'
          : "    print(result)",
  );
  return lines.join("\n");
}
