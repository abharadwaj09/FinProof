"use client";
import { useState } from "react";
import { mock, sharedDemo, remove, explain, type Doc } from "@/lib/api";
import { noFigures } from "@/lib/filing";
import { useReports } from "@/lib/reports";
import { FileText, Trash2, CheckCircle2, ArrowRight } from "lucide-react";
import Link from "next/link";
import { ReportPicker } from "@/components/report-picker";
export default function Library() {
  const reports = useReports();
  const { docs, error, progress, selected, select, reload } = reports;
  const [message, setMessage] = useState("");
  async function discard(d: Doc) {
    if (
      !confirm(
        sharedDemo(d.document_id)
          ? "Remove the demo from this library?"
          : "Delete " + d.filename + " and its facts and history?",
      )
    )
      return;
    setMessage("");
    try {
      await remove(d.document_id);
      if (d.document_id === selected) select("");
      reload();
    } catch (e) {
      setMessage(explain(e));
    }
  }
  return (
    <div className="library">
      <h1>Library</h1>
      <p className="sub">
        Upload an annual report to ask questions and check the original figures.
      </p>
      <ReportPicker reports={reports} library />
      {message && <p role="alert">{message}</p>}
      <section className="reports">
        <h2>Your reports</h2>
        {!mock && docs?.some((d) => d.status === "ready") && (
          <Link className="open py-3 underline" href="/research">
            Inspect disclosures and compare reports <ArrowRight size={16} />
          </Link>
        )}
        {!docs && !error && <p role="status">Loading reports…</p>}
        {docs?.length === 0 && (
          <p className="sub">
            No reports yet. Upload a PDF or load the demo above.
          </p>
        )}
        {docs?.map((d) => {
          const id = d.document_id,
            s = progress[id],
            ready = d.status === "ready";
          return (
            <div className="report" key={id}>
              <FileText size={26} strokeWidth={1.5} />
              <button
                className="reportName"
                aria-pressed={selected === id}
                onClick={() => select(id)}
              >
                <strong>{d.filename}</strong>
                <small>
                  {d.company && d.company + " · "}
                  {d.page_count} pages{selected === id ? " · Selected" : ""}
                </small>
              </button>
              {ready && d.has_facts === false ? (
                <p role="status" className="sub">
                  {noFigures}
                </p>
              ) : ready ? (
                <>
                  <span className="ready">
                    <CheckCircle2 size={16} /> Ready
                  </span>
                  <Link
                    className="open"
                    href="/analyst"
                    onClick={() => select(id)}
                  >
                    Open in Ask <ArrowRight size={15} />
                  </Link>
                </>
              ) : (
                <div role="status">
                  {s?.error || d.status}{" "}
                  {d.status !== "failed" && (
                    <>
                      <progress value={s?.progress} max={100} /> {s?.progress}%
                    </>
                  )}
                </div>
              )}
              <button
                aria-label={
                  (sharedDemo(d.document_id) ? "Remove " : "Delete ") +
                  d.filename
                }
                onClick={() => discard(d)}
              >
                <Trash2 size={17} />
              </button>
            </div>
          );
        })}
      </section>
    </div>
  );
}
