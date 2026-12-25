"use client";
import { useState } from "react";
import { sharedDemo, remove, explain, type Doc } from "@/lib/api";
import { noFigures } from "@/lib/filing";
import { useReports } from "@/lib/reports";
import { FileText, Trash2, Check, ArrowRight } from "lucide-react";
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
      <header className="pageHeader">
        <h1>My Reports</h1>
        <p className="sub">Manage annual reports and choose a filing to explore.</p>
      </header>
      <ReportPicker reports={reports} library />
      {message && <p role="alert">{message}</p>}
      <section className="reports">
        <h2>Your reports</h2>
        {!docs && !error && <p role="status">Loading reports…</p>}
        {docs?.length === 0 && (
          <p className="sub">
            No reports yet. Upload a PDF or load the Apple sample above.
          </p>
        )}
        {docs?.map((d) => {
          const id = d.document_id,
            s = progress[id],
            ready = d.status === "ready";
          return (
            <div className="report" key={id}>
              <span className="pdfGlyph pdfGlyphSm" aria-hidden>
                <FileText size={22} strokeWidth={1.7} />
                <span className="pdfGlyphTag">PDF</span>
              </span>
              <button
                className="reportName"
                aria-pressed={selected === id}
                onClick={() => select(id)}
              >
                <strong>{d.filename}</strong>
                <small>
                  {d.company && d.company + " · "}
                  {d.fiscal_year ? d.fiscal_year + " · " : ""}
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
                    <Check size={14} aria-hidden /> Ready
                  </span>
                  <Link
                    className="open"
                    href="/analyst"
                    onClick={() => select(id)}
                  >
                    Open in Ask <ArrowRight size={15} aria-hidden />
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
      <section id="saved" className="savedSection">
        <h2>Saved Answers</h2>
        <p className="sub">
          Session-verified answers stay inside your current browser session in{" "}
          <Link href="/analyst" className="textLink">
            Ask
          </Link>{" "}
          so private filings never leak across users.
        </p>
      </section>
    </div>
  );
}
