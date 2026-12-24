"use client";
import { useState, useEffect, useRef } from "react";
import Link from "next/link";
import {
  type Doc,
  type Citation,
  type Cell,
  type Findings,
  filingFacts,
  explain,
  research,
  mock,
} from "@/lib/api";
import { useReports } from "@/lib/reports";
import { Button } from "@/components/ui/button";
import { NumberChip } from "@/components/evidence";
import Viewer from "@/components/viewer";

function Choices({ id, label }: { id: string; label: string }) {
  const [cells, setCells] = useState<Cell[]>();
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    filingFacts(id, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted)
          setCells(
            data.statements.flatMap((s) =>
              s.sections.flatMap((group) =>
                group.rows.flatMap((row) =>
                  row.cells.filter((c) => c.verified),
                ),
              ),
            ),
          );
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(explain(e));
      });
    return () => controller.abort();
  }, [id]);
  return (
    <label className="grid gap-2">
      Statement figure
      <select
        name={label}
        required
        aria-label={label}
        className="min-w-0 w-full truncate border-b py-3"
      >
        <option value="">
          {!cells
            ? "Loading figures…"
            : cells.length
              ? "Select a figure"
              : "No verified figures"}
        </option>
        {cells?.map((c) => (
          <option key={c.fact_id} value={c.fact_id}>
            {c.metric_raw} · {c.period} · {c.statement?.replaceAll("_", " ")} ·{" "}
            {c.raw_text}
          </option>
        ))}
      </select>
      {error && <span role="alert">{error}</span>}
    </label>
  );
}

function Evidence({ report }: { report: Findings["reports"][number] }) {
  const { cell, company, notes, passages, steps } = report;
  const [target, setTarget] = useState<{ citation?: Citation; page: number }>();
  const dialog = useRef<HTMLDialogElement>(null);
  function open(page: number, citation?: Citation) {
    setTarget({ page, citation });
    dialog.current?.showModal();
  }
  return (
    <article className="min-w-0 border-t pt-5 [overflow-wrap:anywhere]">
      <h2>{company}</h2>
      <p className="sub">
        {report.filename} · {cell.period}{" "}
        {report.year_end && "· " + report.year_end}
      </p>
      <p className="my-4">
        {cell.metric_raw} {report.restated && "· Restated"}
      </p>
      <NumberChip onClick={() => open(cell.pdf_page_index + 1, cell)}>
        {cell.raw_text}
      </NumberChip>{" "}
      × {cell.scale.toLocaleString()} {cell.currency} ·{" "}
      {cell.fact_type.replaceAll("_", " ")}
      {steps.map((step, i) => (
        <details key={step.label} className="my-4">
          <summary className="cursor-pointer">
            {step.label} · {step.answer}
          </summary>
          <div className="flex flex-wrap items-center gap-2 py-3">
            {step.inputs.map((input, j) => (
              <span key={j}>
                {j > 0 && (i === 0 ? " + " : " ÷ ")}
                <NumberChip
                  onClick={() =>
                    open(
                      step.citations[j].pdf_page_index + 1,
                      step.citations[j],
                    )
                  }
                >
                  {input}
                </NumberChip>
              </span>
            ))}
            {i === 1 && " × 100"}
          </div>
          <p className="sub">
            Inputs as printed. The calculation uses base units.
          </p>
        </details>
      ))}
      <h3 className="mt-6 font-semibold">Linked disclosures</h3>
      {!notes.length && <p className="sub">No footnote found</p>}
      {notes.map((n) => (
        <div key={n.marker}>
          {n.pdf_page_index == null ? (
            <p>{n.marker} · no footnote found</p>
          ) : (
            <>
              <button
                className="inspect"
                onClick={() => open(n.pdf_page_index! + 1)}
              >
                {n.marker} · PDF page {n.pdf_page_index + 1} →
              </button>
              <p>{n.excerpt}</p>
              {n.breakdown && (
                <details open className="my-4">
                  <summary>Components sum to the statement amount</summary>
                  {n.breakdown.map((part, i) => (
                    <p
                      className="flex justify-between gap-3 border-b py-2"
                      key={i}
                    >
                      {part.path.join(" / ")}
                      <button
                        className="underline"
                        onClick={() => open(n.pdf_page_index! + 1)}
                      >
                        {part.raw_text}
                      </button>
                    </p>
                  ))}
                </details>
              )}
            </>
          )}
        </div>
      ))}
      {passages.map((p, i) => (
        <details key={i} className="my-4">
          <summary className="cursor-pointer">
            Related passage · PDF page {p.pdf_page_index + 1}
          </summary>
          <p className="my-2 whitespace-pre-line">{p.text}</p>
          <button
            className="inspect"
            onClick={() => open(p.pdf_page_index + 1)}
          >
            Read in filing →
          </button>
        </details>
      ))}
      <dialog
        ref={dialog}
        aria-label="Research source"
        onClose={() => setTarget(undefined)}
        className="m-auto w-[96vw] max-w-5xl bg-background text-foreground backdrop:bg-black/50"
      >
        <button
          className="inspect px-4"
          onClick={() => dialog.current?.close()}
        >
          Close source
        </button>
        <div className="flex h-[78dvh]">
          {target && (
            <Viewer
              id={cell.document_id}
              citation={target.citation}
              jump={target}
            />
          )}
        </div>
      </dialog>
    </article>
  );
}

function Study({ docs, selected }: { docs: Doc[]; selected: string }) {
  const [first, choose] = useState(selected),
    [second, compare] = useState("");
  const [results, show] = useState<Findings>();
  const [busy, wait] = useState(false),
    [error, fail] = useState("");
  return (
    <>
      <form
        onChange={() => {
          show(undefined);
          fail("");
        }}
        onSubmit={async (e) => {
          e.preventDefault();
          const fields = new FormData(e.currentTarget);
          const selections = [first, second]
            .filter(Boolean)
            .map((id, i) => ({
              document_id: id,
              fact_id: String(fields.get(i ? "Second figure" : "First figure")),
            }));
          wait(true);
          fail("");
          show(undefined);
          try {
            show(
              await research({
                selections,
                query: String(fields.get("query")),
              }),
            );
          } catch (e) {
            fail(explain(e));
          } finally {
            wait(false);
          }
        }}
      >
        <fieldset
          disabled={busy}
          className="my-6 grid min-w-0 gap-6 md:grid-cols-2"
        >
          {[first, second].map((id, i) => (
            <div key={i} className="grid min-w-0 content-start gap-4">
              <label className="grid gap-2">
                {i ? "Compare with (optional)" : "Report"}
                <select
                  className="w-full min-w-0 truncate border-b py-3"
                  required={!i}
                  value={id}
                  onChange={(e) => {
                    if (i) compare(e.target.value);
                    else {
                      choose(e.target.value);
                      compare("");
                    }
                  }}
                >
                  <option value="">
                    {i ? "Single report" : "Select a report"}
                  </option>
                  {docs
                    .filter((d) => !i || d.document_id !== first)
                    .map((d) => (
                      <option key={d.document_id} value={d.document_id}>
                        {d.filename}
                      </option>
                    ))}
                </select>
              </label>
              {id && (
                <Choices
                  key={id}
                  id={id}
                  label={i ? "Second figure" : "First figure"}
                />
              )}
            </div>
          ))}
          <label className="grid gap-2 md:col-span-2">
            Search filing text (optional)
            <input
              className="min-w-0 border-b py-3"
              name="query"
              maxLength={180}
              placeholder="Accounting policies, litigation or restatements"
            />
          </label>
          <Button className="justify-self-start">
            {busy ? "Checking sources…" : "Inspect evidence"}
          </Button>
        </fieldset>
      </form>
      {error && <p role="alert">{error}</p>}
      {results && (
        <>
          <a
            className="inspect"
            download="financial-evidence.json"
            href={
              "data:application/json;charset=utf-8," +
              encodeURIComponent(JSON.stringify(results, null, 2))
            }
          >
            Download evidence report
          </a>
          {results.difference && (
            <h2>First less second · {results.difference}</h2>
          )}
          {results.caution && <p role="status">{results.caution}</p>}
          <p className="sub mb-5">
            Statement cells are checked against the PDF. Search matches are
            excerpts. Review the surrounding text before drawing legal or
            accounting conclusions.
          </p>
          <div
            className={
              "grid gap-8 " + (second ? "md:grid-cols-2" : "max-w-2xl")
            }
          >
            {results.reports.map((r) => (
              <Evidence key={r.cell.fact_id} report={r} />
            ))}
          </div>
        </>
      )}
    </>
  );
}

export default function Research() {
  const { docs, current, error } = useReports();
  const ready = docs?.filter(
    (d) => d.status === "ready" && d.has_facts !== false,
  );
  return (
    <div className="library">
      <Link className="underline" href="/library">
        Library
      </Link>
      <h1 className="mt-6">Filing research</h1>
      <p className="sub">
        Inspect a figure alongside its notes or compare two reports. Select
        total revenue to check gross margin when both cost and gross profit are
        available.
      </p>
      {mock ? (
        <p>Use a live filing to inspect disclosures.</p>
      ) : error ? (
        <p role="alert">{error}</p>
      ) : !ready ? (
        <p>Loading reports…</p>
      ) : !ready.length ? (
        <Link href="/library">Upload a report to begin →</Link>
      ) : (
        <Study
          docs={ready}
          selected={
            ready.find((d) => d.document_id === current?.document_id)
              ?.document_id ?? ""
          }
        />
      )}
    </div>
  );
}
