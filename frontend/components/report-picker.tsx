"use client";
import { useRef, useState } from "react";
import { flushSync } from "react-dom";
import { ChartNoAxesColumn, Layers, MessageSquareText } from "lucide-react";
import Link from "next/link";
import { upload, explain, mock } from "@/lib/api";
import type { useReports } from "@/lib/reports";
import { FpIcon } from "./fp-icon";

type Reports = ReturnType<typeof useReports>;

export function ReportSwitcher({ reports }: { reports: Reports }) {
  const { current, select, docs } = reports;
  const panel = useRef<HTMLDialogElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const options = docs?.filter((d) => current || !d.is_sample);
  if (!options?.length) return null;
  const label = (d: NonNullable<typeof current>) =>
    [
      d.company || d.filename,
      d.fiscal_year ? "FY" + String(d.fiscal_year).replace(/^FY/, "") : "",
      d.form?.toUpperCase(),
    ]
      .filter(Boolean)
      .join(" · ");
  function show() {
    const button = trigger.current,
      dialog = panel.current;
    if (!button || !dialog) return;
    const rect = button.getBoundingClientRect();
    // DOMRect is in viewport pixels. The dialog uses scaled layout pixels.
    const scale = rect.width / button.offsetWidth || 1;
    dialog.style.setProperty(
      "--picker-left",
      Math.max(
        12,
        Math.min(innerWidth / scale - 362, rect.right / scale - 350),
      ) + "px",
    );
    dialog.style.setProperty(
      "--picker-top",
      Math.max(
        12,
        Math.min(innerHeight / scale - 340, rect.bottom / scale + 12),
      ) + "px",
    );
    dialog.showModal();
  }
  return (
    <div className="fileSelector">
      <button
        type="button"
        ref={trigger}
        aria-haspopup="dialog"
        aria-label={"Selected report: " + (current?.filename || "None")}
        onClick={show}
      >
        <span>{current ? label(current) : "Select report"}</span>
        <FpIcon name="expand-more" size={21} />
      </button>
      <dialog
        ref={panel}
        className="pickerPopup"
        aria-label="Choose a report"
        onClick={(e) => {
          if (e.target === e.currentTarget) panel.current?.close();
        }}
      >
        <div>
          <div className="pickerTitle">
            <strong>Choose a report</strong>
            <button
              aria-label="Close report selector"
              onClick={() => panel.current?.close()}
            >
              <FpIcon name="close" />
            </button>
          </div>
          {options.map((d) => (
            <button
              type="button"
              className="pickerItem"
              key={d.document_id}
              disabled={d.status !== "ready"}
              aria-pressed={d.document_id === current?.document_id}
              onClick={() => {
                reports.clearCompare();
                select(d.document_id);
                panel.current?.close();
              }}
            >
              <FpIcon name="document" size={21} />
              <span>
                {label(d)}
                <small>
                  {d.filename}
                  {d.status !== "ready" ? " · " + d.status : ""}
                </small>
              </span>
              {d.document_id === current?.document_id && (
                <FpIcon name="check" size={20} />
              )}
            </button>
          ))}
          <Link href="/library" onClick={() => panel.current?.close()}>
            <FpIcon name="folder" size={21} />
            Manage reports <FpIcon name="continue" size={17} />
          </Link>
        </div>
      </dialog>
    </div>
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
          <legend className="sub">
            Select 2 to 5 ready reports to compare
          </legend>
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
  const [showExample, setShowExample] = useState(false);
  function toggleExample() {
    const update = () => setShowExample((visible) => !visible);
    if (
      !document.startViewTransition ||
      matchMedia("(prefers-reduced-motion: reduce)").matches
    ) {
      update();
      return;
    }
    document.startViewTransition(() => flushSync(update));
  }

  const [calculation, setCalculation] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  async function add(file?: File) {
    if (busy) return;
    if (file && !file.name.toLowerCase().endsWith(".pdf")) {
      setMessage("Select a PDF document. Images aren’t supported.");
      return;
    }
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
          <span className="pdfIconAccent">
            <FpIcon name="pdf" size={56} />
          </span>
          {fileInput}
          <button
            type="button"
            className="primaryBtn"
            disabled={busy}
            onClick={() => input.current?.click()}
          >
            <FpIcon name="upload" size={16} />
            {busy ? "Uploading report…" : "Upload annual report"}
          </button>
          <p className="sub">
            <span className="wideLabel">
              Choose a PDF with selectable text. Scans aren’t supported.
            </span>
            <span className="shortLabel">
              Selectable text only · No scanned PDFs
            </span>
          </p>
        </section>
        {mock && (
          <p className="sub demoNotice">Offline · Apple’s 10-K only</p>
        )}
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
            Open Apple’s 10-K <FpIcon name="continue" size={14} />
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
        <div className="welcomeIntro">
          <p className="welcomeEyebrow">Annual report analysis</p>
          <h1 className="welcomeTitle" aria-label="Make sense of annual reports.">
            Make sense of
            <br />
            annual{" "}
            <span className="welcomeAccent">
              reports
              <span className="welcomeUnderline" aria-hidden />
            </span>
            .
          </h1>
          <p className="welcomeSubtitle">
            Ask questions, explore financial statements and check answers
            against the filing.
          </p>
          <ul className="welcomeFeatures">
            <li>
              <MessageSquareText aria-hidden="true" />
              Ask in
              <br />
              natural language
            </li>
            <li>
              <Layers aria-hidden="true" />
              Analyze
              <br />
              statements
            </li>
            <li>
              <ChartNoAxesColumn aria-hidden="true" />
              Benchmark
              <br />
              performance
            </li>
          </ul>
          <div className="reportIllustration" aria-hidden="true" />
        </div>
        <div className="welcomeUpload">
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
            <span className="pdfIconAccent">
              <FpIcon name="pdf" size={56} />
            </span>
            {fileInput}
            <button
              type="button"
              className="primaryBtn"
              disabled={busy}
              onClick={() => input.current?.click()}
            >
              <FpIcon name="upload" size={16} />
              {busy ? "Uploading report…" : "Upload annual report"}
            </button>
            <p className="sub">
              <span className="wideLabel">
                Choose a PDF with selectable text. Scans aren’t supported.
              </span>
              <span className="shortLabel">
                Selectable text only · No scanned PDFs
              </span>
            </p>
          </section>

          {mock && (
            <p className="sub demoNotice">Offline · Apple’s 10-K only</p>
          )}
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
              Open Apple’s 10-K <FpIcon name="continue" size={14} />
            </button>
            <ReportSwitcher reports={reports} />
          </div>
        </div>
      </div>
      <div className="welcomeDividerWrap">
        <button
          type="button"
          className="exampleToggle"
          aria-controls="example"
          aria-label={showExample ? "Collapse example" : "Show example"}
          aria-expanded={showExample}
          onClick={toggleExample}
        >
          <FpIcon
            name={showExample ? "chevron-right" : "chevron-left"}
            size={22}
          />
        </button>
      </div>

      <aside
        id="example"
        inert={!showExample}
        className="welcomeRight"
        aria-label="Example verified answer"
      >
        <div className="exampleMeta">
          <span className="examplePill">Example</span>
          <span className="sub">Apple / FY2026</span>
        </div>

        <div className="compactExample">
          <strong>How much did net sales grow?</strong>
          <button
            aria-expanded={calculation}
            onClick={() => setCalculation(!calculation)}
          >
            15.06% · {calculation ? "Hide" : "View"} supporting figures ↗
          </button>
        </div>
        <div className="exampleQuestion">
          <FpIcon name="person" size={18} />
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
                <FpIcon name="verified" size={13} /> Verified
              </span>
              <button
                type="button"
                className="exampleCalcLink"
                aria-expanded={calculation}
                onClick={() => setCalculation(!calculation)}
              >
                {calculation ? "Hide calculation" : "View calculation"}{" "}
                <FpIcon name="open-source" size={13} />
              </button>
            </div>
          </div>
        </div>

        {calculation && (
          <p className="exampleMath">
            (478,834 − 416,161) ÷ 416,161 × 100 ≈ 15.06%
          </p>
        )}
        <div
          className={"exampleCardShadow" + (calculation ? " showFigures" : "")}
        >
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
    </section>
  );
}
