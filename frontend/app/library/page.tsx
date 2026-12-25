"use client";
import { useState } from "react";
import { sharedDemo, remove, explain, type Doc } from "@/lib/api";
import { noFigures } from "@/lib/filing";
import { useReports } from "@/lib/reports";
import Link from "next/link";
import { ReportPicker } from "@/components/report-picker";
import { FpIcon } from "@/components/fp-icon";

type SavedItem = {
  id: string;
  question: string;
  answer?: string;
  value?: string;
  status: string;
  document_id?: string;
  company?: string;
  saved_at: string;
};

const SAVED_KEY = "finproof.savedAnswers";

export default function Library() {
  const reports = useReports();
  const { docs, error, progress, selected, select, reload } = reports;
  const [message, setMessage] = useState("");
  const [saved, setSaved] = useState<SavedItem[]>(() => {
    if (typeof window === "undefined") return [];
    try {
      const raw = sessionStorage.getItem(SAVED_KEY);
      return raw ? (JSON.parse(raw) as SavedItem[]) : [];
    } catch {
      return [];
    }
  });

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

  function removeSaved(id: string) {
    const next = saved.filter((s) => s.id !== id);
    setSaved(next);
    sessionStorage.setItem(SAVED_KEY, JSON.stringify(next));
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
              <span className="pdfIconAccent">
                <FpIcon name="pdf" size={28} />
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
                    <FpIcon name="verified" size={13} /> Ready
                  </span>
                  <Link
                    className="open"
                    href="/analyst"
                    onClick={() => select(id)}
                  >
                    Open in Ask <FpIcon name="continue" size={14} />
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
                <FpIcon name="delete" size={18} />
              </button>
            </div>
          );
        })}
      </section>
      <section id="saved" className="savedSection">
        <h2>Saved Answers</h2>
        {saved.length === 0 ? (
          <p className="sub">
            No saved answers yet. Click the bookmark icon on any verified answer
            in{" "}
            <Link href="/analyst" className="textLink">
              Ask
            </Link>{" "}
            to keep it inside this browser session.
          </p>
        ) : (
          <ul className="savedList">
            {saved.map((item) => (
              <li key={item.id} className="savedRow">
                <div>
                  <strong>{item.question}</strong>
                  <p className="sub">{item.answer ?? item.value}</p>
                </div>
                <button
                  type="button"
                  aria-label="Remove saved answer"
                  onClick={() => removeSaved(item.id)}
                >
                  <FpIcon name="delete" size={17} />
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
