import { memo } from "react";
import { CheckCircle2, TriangleAlert, CircleMinus } from "lucide-react";
import type { Cell, Calculation, LineItem } from "@/lib/api";
import type { Selection } from "@/components/trail";
import { NumberChip } from "@/components/evidence";

export type Choose = (s: Selection) => void;
export type Results = Map<string, Calculation>;
export function selectCell(cell: Cell): Selection {
  return {
    index: 0,
    answer: {
      operands: [cell],
      citations: [cell],
      checks: cell.checks,
      formula: null,
      answer: cell.display,
      parsed: { operation: "lookup" },
    },
  };
}
export function selectCalculation(c: Calculation): Selection {
  return {
    index: 0,
    calculation: true,
    answer: {
      ...c,
      parsed: {
        operation: c.formula.startsWith("margin(")
          ? "margin"
          : "percent_change",
      },
    },
  };
}
export function Figure({ cell, choose }: { cell?: Cell; choose: Choose }) {
  if (!cell) return <span className="absent">Not presented</span>;
  return (
    <NumberChip className="figure" onClick={() => choose(selectCell(cell))}>
      {!cell.verified && (
        <TriangleAlert size={14} aria-label="Source check failed" />
      )}
      {cell.display}
    </NumberChip>
  );
}
export function Percentage({
  result,
  choose,
}: {
  result?: Calculation;
  choose: Choose;
}) {
  if (!result) return <span className="absent">Not presented</span>;
  const verified = result.status === "verified";
  return (
    <NumberChip
      className="figure change"
      onClick={() => choose(selectCalculation(result))}
    >
      {result.result ? (
        <>
          {verified ? (
            <CheckCircle2 size={14} aria-label="Verified" />
          ) : (
            <TriangleAlert size={14} aria-label="Verified with caveats" />
          )}
          {result.answer.replace(" (percentage)", "")}
        </>
      ) : (
        <>
          <CircleMinus size={14} />
          Insufficient evidence
        </>
      )}
    </NumberChip>
  );
}
const TableFigure = memo(Figure);
export function StatementRow({
  pending,
  line,
  years,
  choose,
  results,
}: {
  pending?: boolean;
  line: LineItem;
  years: string[];
  choose: Choose;
  results: Results;
}) {
  const sample = line.cells[0];
  return (
    <tr
      data-metric={line.metric}
      className={
        /^(total |net income$|operating income$|gross margin$)/i.test(
          line.label,
        )
          ? "subtotal"
          : ""
      }
    >
      <th scope="row">
        {line.label}
        {!line.metric && <small>Unmapped</small>}
        {sample?.fact_type === "count" && (
          <small>
            Shares (
            {new Map([
              [1, "units"],
              [1000, "thousands"],
              [1000000, "millions"],
              [1000000000, "billions"],
            ]).get(sample.scale) ?? "scale unclear"}
            )
          </small>
        )}
        {sample?.fact_type === "per_share" && (
          <small>{sample.currency || "Currency unclear"} per share</small>
        )}
      </th>
      {years.map((year) => (
        <td key={year} data-year={year}>
          <TableFigure
            cell={line.cells.find((c) => c.period === year)}
            choose={choose}
          />
        </td>
      ))}
      <td>
        {line.change_program && pending ? (
          <span className="absent">Checking…</span>
        ) : line.change_program ? (
          <Percentage
            result={results.get(line.change_program)}
            choose={choose}
          />
        ) : (
          <span className="absent">{line.unavailable}</span>
        )}
      </td>
    </tr>
  );
}
