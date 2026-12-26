import {
  BarChart,
  Bar,
  Line,
  LineChart,
  ResponsiveContainer,
  XAxis,
  YAxis,
  Tooltip,
} from "recharts";
import type { components } from "@/lib/schema";
import type { Cell } from "@/lib/api";
import {
  Figure,
  Percentage,
  selectCell,
  selectCalculation,
  type Choose,
  type Results,
} from "./figures";

const navy = "var(--chart-main)",
  green = "var(--chart-alt)",
  slate = "var(--slate)";
const groups = [
  ["current_assets", "Current assets", navy, "Assets"],
  ["noncurrent_assets", "Non-current assets", green, "Assets"],
  [
    "current_liabilities",
    "Current liabilities",
    slate,
    "Liabilities and equity",
  ],
  [
    "noncurrent_liabilities",
    "Non-current liabilities",
    navy,
    "Liabilities and equity",
  ],
  ["equity", "Shareholders’ equity", green, "Liabilities and equity"],
] as const;
const tick = { fill: slate, fontSize: 12 };
function Key({ color, label }: { color: string; label: string }) {
  return (
    <span className="plotKey">
      <i style={{ backgroundColor: color }} />
      {label}
    </span>
  );
}
function Composition({
  latest,
  get,
  choose,
}: {
  latest: string;
  get: (key: string, year: string) => Cell | undefined;
  choose: Choose;
}) {
  const items = groups.map(([key, label, color, side]) => ({
    key,
    label,
    color,
    side,
    cell: get(key, latest),
  }));
  if (items.some((item) => !item.cell?.usd_millions))
    return (
      <p className="sub">
        Composition needs all five verified balance sheet groups.
      </p>
    );
  const data = ["Assets", "Liabilities and equity"].map((side) => ({
    side,
    ...Object.fromEntries(
      items
        .filter((item) => item.side === side)
        .map((item) => [item.key, item.cell?.usd_millions]),
    ),
  }));
  return (
    <figure
      className={
        items.some((i) => String(i.cell?.usd_millions).startsWith("-"))
          ? "composition"
          : "composition positiveComposition"
      }
    >
      <figcaption>
        <span className="wideLabel">
          Balance sheet composition · {latest} · USD millions
        </span>
        <span className="shortLabel">Asset composition</span>
      </figcaption>
      <div className="balanceStrips">
        {["Assets", "Liabilities and equity"].map((side) => (
          <div key={side}>
            <strong>{side}</strong>
            <div>
              {items
                .filter((i) => i.side === side)
                .map((i) => (
                  <button
                    key={i.key}
                    style={{ flexGrow: i.cell?.usd_millions ?? "0" }}
                    onClick={() => i.cell && choose(selectCell(i.cell))}
                    title={i.label}
                    aria-label={`${i.label} ${i.cell?.raw_text}`}
                  >
                    <span>
                      {i.key === "equity"
                        ? "Equity"
                        : i.key.startsWith("non")
                          ? "Non-current"
                          : "Current"}{" "}
                      {i.cell?.raw_text}
                    </span>
                  </button>
                ))}
            </div>
          </div>
        ))}
      </div>
      <div className="plot" aria-hidden="true">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} layout="vertical" accessibilityLayer={false}>
            <XAxis type="number" hide />
            <YAxis
              dataKey="side"
              type="category"
              tick={tick}
              width={133}
              tickLine={false}
              axisLine={false}
            />
            <Tooltip filterNull shared={false} cursor={false} />
            {items.map(({ key, label, color, cell }) => (
              <Bar
                key={key}
                name={label}
                dataKey={key}
                fill={color}
                stackId="composition"
                barSize={28}
                isAnimationActive={false}
                onClick={() => cell && choose(selectCell(cell))}
              />
            ))}
          </BarChart>
        </ResponsiveContainer>
      </div>
      <table className="groupValues">
        <caption className="sr-only">
          Balance sheet composition in USD millions
        </caption>
        <tbody>
          {items.map((item) => (
            <tr key={item.key}>
              <th scope="row">
                <Key color={item.color} label={item.label} />
              </th>
              <td>
                <Figure cell={item.cell} choose={choose} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </figure>
  );
}
type Props = {
  kind: string;
  sections: components["schemas"]["Section"][];
  years: string[];
  results: Results;
  margins: Record<string, string>;
  choose: Choose;
};
export function Charts({
  kind,
  sections,
  years,
  results,
  margins,
  choose,
}: Props) {
  if (kind === "cash_flow") return null;
  const cells = sections.flatMap((s) => s.rows.flatMap((r) => r.cells));
  function get(key: string, year: string) {
    const matches = cells.filter(
      (c) => c.metric_normalized === key && c.period === year,
    );
    return matches.length === 1 ? matches[0] : undefined;
  }
  if (kind === "balance")
    return <Composition latest={years[0]} get={get} choose={choose} />;
  function verifiedAmount(key: string, year: string) {
    const cell = get(key, year);
    return cell?.verified === true && cell.usd_millions
      ? cell.usd_millions
      : null;
  }
  function verifiedMargin(year: string) {
    const margin = results.get(margins[year]);
    return margin?.status === "verified" && margin.result ? margin : undefined;
  }
  const hasBarData = years.some(
    (year) =>
      Boolean(verifiedAmount("revenue", year)) &&
      Boolean(verifiedAmount("net_income", year)),
  );
  const hasMarginData = years.some((year) => Boolean(verifiedMargin(year)));
  if (!hasBarData && !hasMarginData) return null;
  const data = years
    .slice()
    .reverse()
    .map((year) => {
      const margin = verifiedMargin(year);
      return {
        year,
        revenue: verifiedAmount("revenue", year),
        profit: verifiedAmount("net_income", year),
        margin: margin ? margin.answer.split("%")[0] : null,
      };
    });
  return (
    <>
      <div className="plots">
        {hasBarData && (
          <figure>
            <figcaption>Net sales &amp; net income</figcaption>
            <div className="legend">
              <Key color={navy} label="Net sales" />
              <Key color={green} label="Net income" />
            </div>
            <div className="plot" aria-hidden="true">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart
                  data={data}
                  accessibilityLayer={false}
                  barCategoryGap="20%"
                >
                  <XAxis
                    dataKey="year"
                    tickLine={false}
                    axisLine={false}
                    tick={tick}
                  />
                  <YAxis
                    hide
                    domain={[0, "dataMax"]}
                    tickLine={false}
                    axisLine={false}
                    tick={tick}
                    tickFormatter={(v) => v.toLocaleString("en-US")}
                  />
                  <Tooltip cursor={false} />
                  {(["revenue", "net_income"] as const).map((key) => (
                    <Bar
                      key={key}
                      name={key === "revenue" ? "Revenue" : "Net income"}
                      dataKey={key === "revenue" ? "revenue" : "profit"}
                      maxBarSize={35}
                      radius={[4, 4, 0, 0]}
                      fill={key === "revenue" ? navy : green}
                      isAnimationActive={false}
                      onClick={(_, i) => {
                        const cell = get(key, data[i].year);
                        if (cell?.verified === true) choose(selectCell(cell));
                      }}
                    />
                  ))}
                </BarChart>
              </ResponsiveContainer>
            </div>
          </figure>
        )}
        <figure>
          <figcaption>Operating margin · percent</figcaption>
          <div className="legend">
            <Key color={navy} label="Operating income ÷ revenue" />
          </div>
          {hasMarginData ? (
            <div className="plot" aria-hidden="true">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart
                  data={data}
                  accessibilityLayer={false}
                  margin={{ right: 24 }}
                >
                  <XAxis
                    dataKey="year"
                    tickLine={false}
                    axisLine={false}
                    tick={tick}
                  />
                  <YAxis
                    width={55}
                    tickLine={false}
                    axisLine={false}
                    tick={tick}
                    domain={["auto", "auto"]}
                    tickFormatter={(v) => `${v}%`}
                  />
                  <Tooltip />
                  <Line
                    name="Operating margin"
                    type="linear"
                    dataKey="margin"
                    unit="%"
                    stroke={navy}
                    strokeWidth={3}
                    dot={{ r: 5, fill: navy, stroke: "white", strokeWidth: 2 }}
                    activeDot={({ cx, cy, index }) => (
                      <circle
                        cx={cx}
                        cy={cy}
                        r={7}
                        fill={navy}
                        onClick={() => {
                          const item = data[index];
                          const answer = item
                            ? verifiedMargin(item.year)
                            : undefined;
                          if (answer) choose(selectCalculation(answer));
                        }}
                      />
                    )}
                    isAnimationActive={false}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <p className="sub">
              Insufficient verified evidence to compute operating margin.
            </p>
          )}
        </figure>
      </div>
      <details className="plotData">
        <summary>
          <span>View chart data</span>
          <span>Hide chart data</span>
        </summary>
        <div className="sheetScroll">
          <table className="sheet">
            <caption className="sr-only">
              Income trends in USD millions and percent
            </caption>
            <thead>
              <tr>
                <th>Fiscal year</th>
                <th>Revenue</th>
                <th>Net income</th>
                <th>Operating margin</th>
              </tr>
            </thead>
            <tbody>
              {data.map(({ year }) => (
                <tr key={year}>
                  <th scope="row">{year}</th>
                  {["revenue", "net_income"].map((key) => (
                    <td key={key}>
                      <Figure cell={get(key, year)} choose={choose} />
                    </td>
                  ))}
                  <td>
                    <Percentage
                      result={results.get(margins[year])}
                      choose={choose}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </>
  );
}
