"use client";
import { useRef, useState } from "react";
import Link from "next/link";
import {
  ArrowRight,
  ArrowUpRight,
  UploadCloud,
  BookOpen,
  FileText,
} from "lucide-react";
import { upload, explain, mock } from "@/lib/api";
import type { useReports } from "@/lib/reports";
import { Button } from "./ui/button";
type Reports = ReturnType<typeof useReports>;

export function ReportSwitcher({ reports }: { reports: Reports }) {
  const { current, select, docs } = reports;
  const options = docs?.filter((d) => current || !d.is_sample);
  if (!options?.length) return null;
  return (
    <label className="switchReport">
      <FileText size={17} />
      <select
        aria-label="Selected report"
        value={current?.document_id ?? ""}
        onChange={(e) => select(e.target.value)}
      >
        <option value="">
          {current ? "Choose another report…" : "Select report"}
        </option>
        {options.map((d) => (
          <option key={d.document_id} value={d.document_id}>
            {d.filename}
          </option>
        ))}
      </select>
    </label>
  );
}

export function ReportPicker({
  reports,
  library = false,
}: {
  reports: Reports;
  library?: boolean;
}) {
  const { docs, error, reload, select } = reports;
  const sample = docs?.find((d) => d.is_sample);
  const [busy, setBusy] = useState(false),
    [message, setMessage] = useState(""),
    [drag, setDrag] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  async function add(file?: File) {
    if (busy) return;
    setBusy(true);
    setMessage("");
    try {
      const report = file ? await upload(file) : (sample ?? (await upload()));
      select(report.document_id);
      reload();
    } catch (e) {
      setMessage(explain(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      {!library && <h1>Ask any annual report anything.</h1>}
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
            Text-based PDF only · 25 MB maximum. Scanned PDFs aren’t supported.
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
      {mock && <p>Recorded mode · Sample report only</p>}
      {(error || message) && (
        <p role="alert">
          {error || message} {error && <button onClick={reload}>Retry</button>}
        </p>
      )}
      {(!library || (docs && !sample)) && (
        <button className="demo" disabled={busy || !docs} onClick={() => add()}>
          <BookOpen size={20} /> Try the Apple sample <ArrowRight size={16} />
        </button>
      )}

      {!library && (
        <div className="reportChoices">
          <ReportSwitcher reports={reports} />
          <Link
            href="/library"
            aria-label="Upload an annual report"
            className="underline"
          >
            Upload an annual report in Library
          </Link>
        </div>
      )}
    </>
  );
}
