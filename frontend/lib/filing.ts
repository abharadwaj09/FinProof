import type { Cell, Filing } from "./api";

export const noFigures =
  "We couldn’t read any financial statement figures. Choose a complete annual report with selectable text. Scanned PDFs aren’t supported.";

export function questions(data: Filing["data"]) {
  const periods = new Map<string, Set<string>>();
  for (const statement of data.statements) {
    for (const section of statement.sections) {
      for (const row of section.rows) {
        if (
          !row.metric ||
          (row.metric === "net_income" && statement.statement !== "income")
        )
          continue;
        const years = periods.get(row.metric) ?? new Set<string>();
        for (const cell of row.cells) if (cell.verified) years.add(cell.period);
        periods.set(row.metric, years);
      }
    }
  }
  const prompts: string[] = [];
  const latest = (metric: string) =>
    data.periods.find((year) => periods.get(metric)?.has(year));
  function lookup(metric: string, label: string, verb = "was") {
    const year = latest(metric);
    if (year) prompts.push(`What ${verb} ${label} in ${year}?`);
  }
  lookup("net_income", "net income");
  lookup("total_assets", "total assets", "were");
  lookup("operating_cash_flow", "operating cash flow");
  lookup("eps_diluted", "diluted EPS");
  const year = data.periods.find(
    (y) =>
      data.margins[y] &&
      periods.get("operating_income")?.has(y) &&
      periods.get("revenue")?.has(y),
  );
  if (year) prompts.push(`What was operating margin in ${year}?`);
  const [end, start] = data.periods.filter((y) =>
    periods.get("revenue")?.has(y),
  );
  if (start) prompts.push(`What was revenue growth from ${start} to ${end}?`);
  lookup("revenue", "revenue");
  lookup("total_liabilities", "total liabilities", "were");
  lookup("equity", "shareholders’ equity");
  lookup("operating_income", "operating income");
  lookup("cash", "cash and cash equivalents", "were");
  lookup("capex", "capital expenditure");
  if (!prompts.length) {
    for (const [metric, years] of periods) {
      if (years.size) lookup(metric, metric.replaceAll("_", " "));
    }
  }
  return prompts.slice(0, 7);
}

const scales = new Map([
  [1, "units"],
  [1000, "thousands"],
  [1000000, "millions"],
  [10000000, "crore"],
  [1000000000, "billions"],
]);
export function units(cells: Cell[]) {
  const money = cells.filter((c) => c.fact_type === "monetary");
  const labels = new Set(
    money.map((c) =>
      c.currency && scales.has(c.scale)
        ? `${c.currency} ${scales.get(c.scale)}`
        : "Currency or scale unclear",
    ),
  );
  const shares = cells.filter((c) => c.fact_type === "count");
  const amounts = [...labels].join(", ") || "Figures as reported";
  const exceptions = [];
  if (cells.some((c) => c.fact_type === "per_share"))
    exceptions.push("per-share amounts");
  if (shares.length)
    exceptions.push(
      `shares (in ${[...new Set(shares.map((c) => scales.get(c.scale) ?? "unspecified units"))].join(", ")})`,
    );
  return exceptions.length
    ? `${amounts}, except ${exceptions.join(" and ")}`
    : amounts;
}
