"use client";
import { useState, useRef } from "react";
import { upload, sharedDemo, remove, explain, mock, type Doc } from "@/lib/api";
import { noFigures } from "@/lib/filing";
import { useReports } from "@/lib/reports";
import {
  UploadCloud,
  FileText,
  Trash2,
  ArrowUpRight,
  CheckCircle2,
  ArrowRight,
  BookOpen,
} from "lucide-react";
import Link from "next/link";
import { Button } from "@/components/ui/button";
export default function Library() {
  const { docs, progress, error, selected, select, reload } = useReports();
  const [busy, setBusy] = useState(false),
    [message, setMessage] = useState(""),
    [drag, setDrag] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  async function add(file?: File) {
    if (busy) return;
    setBusy(true);
    setMessage("");
    try {
      const report = await upload(file);
      select(report.document_id);
      reload();
    } catch (e) {
      setMessage(explain(e));
    } finally {
      setBusy(false);
    }
  }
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
      <section
        className={"drop " + (drag ? "drag" : "")}
        onDragOver={(e) => {
          e.preventDefault();
          setDrag(true);
        }}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDrag(false);
          if (e.dataTransfer.files[0]) void add(e.dataTransfer.files[0]);
        }}
      >
        <UploadCloud size={35} strokeWidth={1.5} />
        <div>
          <h2>{busy ? "Uploading report…" : "Drop a PDF here"}</h2>
          <p className="sub">
            Choose a report with selectable text. Scanned PDFs aren’t supported.
          </p>
        </div>
        <input
          hidden
          ref={input}
          type="file"
          accept="application/pdf"
          onChange={(e) => {
            if (e.target.files?.[0]) void add(e.target.files[0]);
            e.target.value = "";
          }}
        />
        <Button disabled={busy} onClick={() => input.current?.click()}>
          Choose file <ArrowUpRight size={16} />
        </Button>
      </section>
      {mock && <p>Recorded mode · Apple demo only</p>}
      {(error || message) && (
        <p role="alert">
          {error || message} {error && <button onClick={reload}>Retry</button>}
        </p>
      )}
      {docs && !docs.some((d) => d.is_sample) && (
        <button className="demo" disabled={busy} onClick={() => add()}>
          <BookOpen size={20} /> Try the Apple sample <ArrowRight size={16} />
        </button>
      )}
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
