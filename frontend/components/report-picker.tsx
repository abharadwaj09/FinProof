"use client";
import { useRef, useState } from "react";
import {
  ArrowRight,
  ArrowUp,
  ArrowUpRight,
  ChevronLeft,
  ChevronRight,
  Check,
  FileText,
  UserRound,
} from "lucide-react";
import { upload, explain, mock } from "@/lib/api";
import type { useReports } from "@/lib/reports";

type Reports = ReturnType<typeof useReports>;

export function ReportSwitcher({ reports }: { reports: Reports }) {
  const { current, select, docs } = reports;
  const options = docs?.filter((d) => current || !d.is_sample);
  if (!options?.length) return null;
  return (
    <label className="switchReport">
      <FileText size={16} aria-hidden />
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

export function ComparePicker({ reports }: { reports: Reports }) {
  const { docs, compareIds, toggleCompare, clearCompare } = reports;
  const ready = docs?.filter((d) => d.status === "ready") ?? [];
  const [open, setOpen] = useState(false);
  if (ready.length < 2) return null;
  return (
    <div className="comparePicker">
      <div className="compareBar">
        <button
          type="button"
          className="compareToggle"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          {compareIds.length >= 2
            ? `Comparing ${compareIds.length} reports`
            : "Compare reports"}
        </button>
        {compareIds.length > 0 && (
          <button
            type="button"
            className="compareClear"
            onClick={() => {
              clearCompare();
              setOpen(false);
            }}
          >
            Single report mode
          </button>
        )}
      </div>
      {open && (
        <fieldset className="compareList">
          <legend className="sub">Select 2 to 5 ready reports to compare</legend>
          {ready.map((d) => {
            const checked = compareIds.includes(d.document_id);
            const disabled = !checked && compareIds.length >= 5;
            return (
              <label key={d.document_id} className="compareItem">
                <input
                  type="checkbox"
                  checked={checked}
                  disabled={disabled}
                  onChange={() => toggleCompare(d.document_id)}
                />
                <span>
                  <strong>{d.company || d.filename}</strong>
                  <span className="sub">
                    {" "}
                    · {d.filename}
                    {d.fiscal_year ? ` · ${d.fiscal_year}` : ""}
                    {d.currency ? ` · ${d.currency}` : ""}
                    {d.accounting_basis && d.accounting_basis !== "unspecified"
                      ? ` · ${d.accounting_basis}`
                      : ""}
                  </span>
                </span>
              </label>
            );
          })}
        </fieldset>
      )}
    </div>
  );
}

function PdfGlyph({ size = 40 }: { size?: number }) {
  return (
    <span className="pdfGlyph" style={{ width: size, height: size }} aria-hidden>
      <FileText size={Math.round(size * 0.78)} strokeWidth={1.7} />
      <span className="pdfGlyphTag">PDF</span>
    </span>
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
    [drag, setDrag] = useState(false),
    [showExample, setShowExample] = useState(true);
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

  const fileInput = (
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
  );

  if (library) {
    return (
      <>
        <section
          className={"drop dropLibrary " + (drag ? "drag" : "")}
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
          <PdfGlyph size={44} />
          {fileInput}
          <button
            type="button"
            className="primaryBtn"
            disabled={busy}
            onClick={() => input.current?.click()}
          >
            <ArrowUp size={16} aria-hidden />
            {busy ? "Uploading report…" : "Upload annual report"}
          </button>
          <p className="sub">
            Choose a PDF with selectable text. Scans aren’t supported.
          </p>
        </section>
        {mock && <p className="sub">Recorded mode · Sample report only</p>}
        {(error || message) && (
          <p role="alert">
            {error || message}{" "}
            {error && (
              <button type="button" onClick={reload}>
                Retry
              </button>
            )}
          </p>
        )}
        {docs && !sample && (
          <button
            type="button"
            className="demoLink"
            disabled={busy || !docs}
            onClick={() => add()}
          >
            Try the Apple sample <ArrowRight size={15} aria-hidden />
          </button>
        )}
      </>
    );
  }

  return (
    <section
      className={"welcomeGrid " + (showExample ? "" : "exampleCollapsed")}
      aria-label="FinProof welcome"
    >
      <div className="welcomeLeft">
        <p className="welcomeEyebrow">Annual report analysis</p>
        <h1 className="welcomeTitle">
          Make sense of annual{" "}
          <span className="welcomeAccent">
            reports<span className="welcomeUnderline" aria-hidden />
          </span>
          .
        </h1>
        <p className="welcomeSubtitle">
          Ask questions, explore financial statements and check answers against
          the filing.
        </p>

        <section
          className={"drop dropWelcome " + (drag ? "drag" : "")}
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
          <PdfGlyph size={44} />
          {fileInput}
          <button
            type="button"
            className="primaryBtn"
            disabled={busy}
            onClick={() => input.current?.click()}
          >
            <ArrowUp size={16} aria-hidden />
            {busy ? "Uploading report…" : "Upload annual report"}
          </button>
          <p className="sub">
            Choose a PDF with selectable text. Scans aren’t supported.
          </p>
        </section>

        {mock && <p className="sub">Recorded mode · Sample report only</p>}
        {(error || message) && (
          <p role="alert">
            {error || message}{" "}
            {error && (
              <button type="button" onClick={reload}>
                Retry
              </button>
            )}
          </p>
        )}

        <div className="welcomeActions">
          <button
            type="button"
            className="demoSecondary"
            disabled={busy || !docs}
            onClick={() => add()}
          >
            Try the Apple sample <ArrowRight size={15} aria-hidden />
          </button>
          <ReportSwitcher reports={reports} />
        </div>
      </div>

      <div className="welcomeDividerWrap">
        <button
          type="button"
          className="exampleToggle"
          aria-label={showExample ? "Collapse example" : "Show example"}
          aria-expanded={showExample}
          onClick={() => setShowExample((v) => !v)}
        >
          {showExample ? (
            <ChevronRight size={16} aria-hidden />
          ) : (
            <ChevronLeft size={16} aria-hidden />
          )}
        </button>
      </div>

      {showExample && (
        <aside className="welcomeRight" aria-label="Sample verified answer">
          <div className="exampleMeta">
            <span className="examplePill">Example</span>
            <span className="sub">Apple sample / FY2026</span>
          </div>

          <div className="exampleQuestion">
            <UserRound size={16} aria-hidden />
            <span>How much did net sales grow in 2026?</span>
          </div>

          <div className="exampleAnswerRow">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src="/brand/finproof-mark-color.svg"
              alt=""
              width={32}
              height={32}
              className="exampleMark"
              aria-hidden
            />
            <div>
              <h2 className="exampleHeadline">Net sales grew 15.06%</h2>
              <p className="sub">
                Apple reported $478,834 million in FY2026, up from $416,161
                million in FY2025.
              </p>
              <div className="exampleStatusRow">
                <span className="statusBadge exampleVerified">
                  <Check size={14} aria-hidden /> Verified
                </span>
                <button
                  type="button"
                  className="exampleCalcLink"
                  disabled={busy || !docs}
                  onClick={() => add()}
                >
                  View calculation <ArrowUpRight size={14} aria-hidden />
                </button>
              </div>
            </div>
          </div>

          <div className="exampleCardShadow">
            <div className="exampleCard">
              <h3>Consolidated Statements of Operations</h3>
              <table className="exampleTable">
                <thead>
                  <tr>
                    <th>USD millions</th>
                    <th>FY2026</th>
                    <th>FY2025</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td>Products</td>
                    <td>355,533</td>
                    <td>307,003</td>
                  </tr>
                  <tr>
                    <td>Services</td>
                    <td>123,301</td>
                    <td>109,158</td>
                  </tr>
                  <tr className="exampleTotal">
                    <td>Total net sales</td>
                    <td>478,834</td>
                    <td>416,161</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </aside>
      )}
    </section>
  );
}
