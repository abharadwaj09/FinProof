"use client";
import { startTransition, useState, useEffect } from "react";
import { ReportSwitcher } from "@/components/report-picker";
import { statements, explain, mock, type Doc, type Filing } from "@/lib/api";
import { units } from "@/lib/filing";
import { useReports } from "@/lib/reports";
import dynamic from "next/dynamic";
import type { Selection } from "@/components/trail";
import { StatementRow } from "@/components/statements/figures";

import { EmptyState } from "@/components/evidence";
import "./statements.css";

const Source = dynamic(() =>
  import("@/components/trail").then((m) => m.Source),
);
function PendingCharts() {
  return (
    <div role="status" className="chartSpace">
      Checking chart figures…
    </div>
  );
}
const Charts = dynamic(
  () => import("@/components/statements/charts").then((m) => m.Charts),
  { loading: PendingCharts },
);

const tabs = [
  ["income", "Income statement"],
  ["balance", "Balance sheet"],
  ["cash_flow", "Cash flow"],
] as const;
function Report({ doc }: { doc: Doc }) {
  const [filing, setFiling] = useState<Filing>();
  const [error, setError] = useState("");
  const [attempt, retry] = useState(false);
  const [active, select] = useState(0);
  const [selection, choose] = useState<Selection>();

  useEffect(() => {
    const controller = new AbortController();
    // Download the chart code alongside the facts. Keep PDF controls off the critical path.
    void import("@/components/statements/charts");
    statements(doc.document_id, controller.signal, (data) => {
      if (!controller.signal.aborted)
        setFiling({ data, results: [], pending: true });
    })
      .then((data) => {
        if (!controller.signal.aborted) startTransition(() => setFiling(data));
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(explain(e));
      });
    return () => controller.abort();
  }, [doc.document_id, attempt]);
  if (error)
    return (
      <p role="alert">
        {error}{" "}
        <button
          onClick={() => {
            setError("");
            retry(!attempt);
          }}
        >
          Retry
        </button>
      </p>
    );
  if (!filing)
    return (
      <div role="status" className="skeleton">
        Checking statement figures against the report…
        <i />
        <i />
        <i />
      </div>
    );
  const { data, results } = filing;
  const [kind, title] = tabs[active];
  const statement = data.statements.find((s) => s.statement === kind);
  const years = data.periods;
  const answers = new Map(results.map((r) => [r.formula, r]));
  return (
    <>
      <div
        className="statementTabs"
        role="tablist"
        aria-label="Financial statements"
      >
        {tabs.map(([id, label], i) => (
          <button
            key={id}
            role="tab"
            id={id}
            aria-selected={i === active}
            tabIndex={i === active ? 0 : -1}
            aria-controls="statement"
            onClick={() => select(i)}
            onKeyDown={(e) => {
              const target = (
                {
                  ArrowLeft: [2, 0, 1][i],
                  ArrowRight: [1, 2, 0][i],
                  Home: 0,
                  End: 2,
                } as Record<string, number>
              )[e.key];
              if (target !== undefined) {
                e.preventDefault();
                select(target);
                document.getElementById(tabs[target][0])?.focus();
              }
            }}
          >
            <span className="wideLabel">{label}</span>
            <span className="shortLabel">
              {["Income", "Balance", "Cash flow"][i]}
            </span>
          </button>
        ))}
      </div>
      <div role="tabpanel" id="statement" aria-labelledby={kind} key={kind}>
        {!statement ? (
          <EmptyState
            title="No statement available"
            description="Choose a report that includes this statement."
            showLibrary
          />
        ) : (
          <>
            {filing.pending ? (
              kind === "income" && <PendingCharts />
            ) : (
              <Charts
                kind={kind}
                sections={statement.sections}
                years={years}
                results={answers}
                margins={data.margins}
                choose={choose}
              />
            )}
            {kind !== "cash_flow" && (
              <a className="detailJump" href="#all-figures">
                {kind === "income"
                  ? "Income statement detail"
                  : "View balance sheet"}{" "}
                →
              </a>
            )}
            <h2 className="statementHeading">{title}</h2>
            <p className="sub">
              {units(
                statement.sections.flatMap((section) =>
                  section.rows.flatMap((row) => row.cells),
                ),
              )}
            </p>
            <p className="cue">Scroll for more years →</p>
            <div className="sheetWrap" id="all-figures">
              <div
                role="region"
                aria-label={title}
                tabIndex={0}
                className="sheetScroll"
              >
                <table className="sheet">
                  <thead>
                    <tr>
                      <th scope="col">
                        <span className="wideLabel">Line item</span>
                        <span className="shortLabel">
                          {
                            units(
                              statement.sections.flatMap((s) =>
                                s.rows.flatMap((r) => r.cells),
                              ),
                            ).split(",")[0]
                          }
                        </span>
                      </th>
                      {years.map((y) => (
                        <th key={y} scope="col">
                          {y}
                        </th>
                      ))}
                      <th scope="col">
                        Year-over-year
                        {years.length > 1 && (
                          <small>
                            {years[0]} vs {years[1]}
                          </small>
                        )}
                      </th>
                    </tr>
                  </thead>
                  {statement.sections.map((s, i) => (
                    <tbody key={i}>
                      {s.name && (
                        <tr className="section">
                          <th
                            scope="rowgroup"
                            colSpan={[...years, "label", "change"].length}
                          >
                            {s.name}
                          </th>
                        </tr>
                      )}
                      {s.rows.map((line, j) => (
                        <StatementRow
                          key={j}
                          pending={filing.pending}
                          line={line}
                          years={years}
                          results={answers}
                          choose={choose}
                        />
                      ))}
                    </tbody>
                  ))}
                </table>
              </div>
            </div>
            <p className="sub footnote">
              A dash follows the filing. “n/a” marks a zero base or a change
              from negative to positive. Select a percentage to inspect its
              checks.
            </p>
          </>
        )}
      </div>
      {selection && (
        <Source
          doc={doc}
          selection={selection}
          choose={choose}
          close={() => choose(undefined)}
        />
      )}
    </>
  );
}
export default function Statements() {
  const reports = useReports();
  const { error, reload, current } = reports;
  return (
    <div className="statements">
      <header>
        <div>
          <h1>Statements</h1>
          <p className="sub">
            {current
              ? "USD millions unless otherwise indicated · Select a value to view its source."
              : "Explore financial statements from your annual report."}
          </p>
        </div>
        {mock && <small className="recordedBadge">Recorded mode</small>}
        <ReportSwitcher reports={reports} />
      </header>
      {error ? (
        <p role="alert">
          {error} <button onClick={reload}>Retry</button>
        </p>
      ) : !current ? (
        reports.docs ? (
          <EmptyState
            title="No report selected"
            description="Choose a ready report from My Reports to view its statements."
            showLibrary
          />
        ) : (
          <p role="status">Loading reports…</p>
        )
      ) : current.status === "ready" ? (
        <Report key={current.document_id} doc={current} />
      ) : (
        <EmptyState
          title={`Report ${current.status}`}
          description="Choose a ready report in the library to view statements."
          showLibrary
        />
      )}
    </div>
  );
}
