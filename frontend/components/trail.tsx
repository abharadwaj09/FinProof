import { useMemo, useEffect, useRef, useState } from "react";
import { FpIcon } from "./fp-icon";
import {
  footnotes,
  type Answer,
  type Doc,
  type NarrativeClaim,
} from "@/lib/api";
import { NumberChip } from "./evidence";
import Viewer from "./viewer";
const tabs = ["Evidence", "Calculation", "Verification"] as const;
type Evidence = Pick<
  Answer,
  "operands" | "citations" | "checks" | "formula" | "answer" | "steps"
> & {
  parsed: Pick<Answer["parsed"], "operation">;
  result?: Answer["result"];
  narrative_status?: Answer["narrative_status"];
  narrative_answer?: Answer["narrative_answer"];
  narrative_claims?: Answer["narrative_claims"];
};
export type Selection = {
  answer: Evidence;
  index: number;
  calculation?: boolean;
  narrative?: NarrativeClaim;
};
export function operandSourceTag(op: Answer["operands"][number]) {
  const base =
    op.source_kind === "footnote" || op.fact_id.startsWith("d_")
      ? op.note_number
        ? `Note ${op.note_number}`
        : "Footnote"
      : "Statement";
  return op.restated ? `${base} · Restated` : base;
}
export function name(op: Answer["operands"][number]) {
  return (op.metric_normalized || op.metric_raw)
    .replaceAll("_", " ")
    .replace("eps diluted", "diluted EPS")
    .replace("eps basic", "basic EPS");
}
// Render exact base-unit operands without converting money to JS numbers.
function baseAmount(item: Answer["operands"][number]) {
  const [whole, decimal = ""] = item.value.split(".");
  if (!/^-?\d+$/.test(whole) || !/^[0-9]*$/.test(decimal))
    return item.value + " × " + item.scale;
  const integer = BigInt(whole + decimal) * BigInt(item.scale);
  const digits = (integer < 0n ? -integer : integer)
    .toString()
    .padStart(decimal.length + 1, "0");
  const position = digits.length - decimal.length;
  return (
    (integer < 0n ? "−" : "") +
    BigInt(digits.slice(0, position)).toLocaleString("en-US") +
    (decimal ? "." + digits.slice(position) : "")
  );
}
const SCALE_POWER: Record<number, { shift: number; label: string }> = {
  1000: { shift: 3, label: "thousand" },
  1000000: { shift: 6, label: "million" },
  10000000: { shift: 7, label: "crore" },
  1000000000: { shift: 9, label: "billion" },
};

export function dominantMonetaryScale(
  operands: Answer["operands"],
): number | undefined {
  let maxScale = 0;
  for (const op of operands) {
    if (
      op.fact_type === "monetary" &&
      op.scale in SCALE_POWER &&
      op.scale > maxScale
    ) {
      maxScale = op.scale;
    }
  }
  return maxScale > 0 ? maxScale : undefined;
}

function formatScaledDecimal(value: string, shift: number): string | null {
  const m = /^(-?)(\d+)(?:\.(\d+))?$/.exec(value.trim());
  if (!m) return null;
  const sign = m[1];
  const rawInt = m[2];
  const rawFrac = m[3] ?? "";
  const padded = rawInt.padStart(shift + 1, "0");
  const wholeDigits = padded.slice(0, padded.length - shift);
  const fracDigits = padded.slice(padded.length - shift) + rawFrac;
  const trimmedFrac = fracDigits.replace(/0+$/, "");
  if (!trimmedFrac) {
    const neg = sign && wholeDigits !== "0" ? "-" : "";
    return `${neg}${BigInt(wholeDigits).toLocaleString("en-US")}`;
  }
  // Round HALF_UP to 2 decimal places using exact digit arithmetic
  const d0 = Number(fracDigits[0] ?? "0");
  const d1 = Number(fracDigits[1] ?? "0");
  const d2 = Number(fracDigits[2] ?? "0");
  let cents = BigInt(wholeDigits) * 100n + BigInt(d0 * 10 + d1);
  if (d2 >= 5) cents += 1n;
  if (cents === 0n && trimmedFrac.length > 0) {
    // Non-zero tiny value: keep up to 4 significant decimals
    const neg = sign ? "-" : "";
    return `${neg}0.${fracDigits.slice(0, 4).replace(/0+$/, "")}`;
  }
  const intOut = cents / 100n;
  const fracOut = Number(cents % 100n)
    .toString()
    .padStart(2, "0");
  const neg = sign && cents > 0n ? "-" : "";
  return `${neg}${intOut.toLocaleString("en-US")}.${fracOut}`;
}

export function formatStepValue(
  value: string,
  unit: string,
  type: string,
  scaleHint?: number,
) {
  if (unit === "pp") {
    const n = Number(value);
    return Number.isFinite(n) ? `${n.toFixed(2)} pp` : `${value} pp`;
  }
  if (type === "percent") {
    const n = Number(value);
    return Number.isFinite(n) ? `${n.toFixed(2)}%` : `${value}%`;
  }
  if (type === "ratio") {
    const n = Number(value);
    return Number.isFinite(n) ? n.toFixed(2) : value;
  }
  if (type === "currency") {
    const scaleSpec = scaleHint ? SCALE_POWER[scaleHint] : undefined;
    if (scaleSpec) {
      const scaled = formatScaledDecimal(value, scaleSpec.shift);
      if (scaled) {
        return unit
          ? `${unit} ${scaled} ${scaleSpec.label}`
          : `${scaled} ${scaleSpec.label}`;
      }
    }
    const [whole, decimal = ""] = value.split(".");
    if (/^-?\d+$/.test(whole) && /^[0-9]*$/.test(decimal)) {
      const formatted =
        BigInt(whole).toLocaleString("en-US") +
        (decimal ? "." + decimal.slice(0, 2) : "");
      return unit ? `${formatted} ${unit}` : formatted;
    }
  }
  return unit && unit !== "ratio" ? `${value} ${unit}` : value;
}

export function formula(a: Evidence) {
  if (
    a.steps &&
    a.steps.length > 0 &&
    (a.parsed.operation === "multi_hop" || a.operands.length > 2)
  ) {
    return a.steps.at(-1)!.label;
  }
  const [x, y] = a.operands.map((op) => name(op) + " (" + op.period + ")");
  switch (a.parsed.operation) {
    case "margin":
      return x + " ÷ " + y + " × 100";
    case "ratio":
      return x + " ÷ " + y;
    case "percent_change":
      return "(" + x + " − " + y + ") ÷ " + y + " × 100";
    case "difference":
      return x + " − " + y;
    case "cagr":
      return "((" + y + " ÷ " + x + ") ^ (1 ÷ years) − 1) × 100";
    default:
      return x;
  }
}
export function chips(
  a: Evidence,
  onSelect: (s: Selection) => void,
  active?: Selection,
) {
  return a.operands.map((op, index) => (
    <NumberChip
      key={op.fact_id}
      className="chip"
      aria-pressed={
        active?.answer === a && active.index === index && !active?.narrative
      }
      onClick={() => onSelect({ answer: a, index })}
    >
      {op.raw_text}
      <span>
        {op.period}
        {op.source_kind === "footnote" || op.fact_id.startsWith("d_")
          ? ` · ${operandSourceTag(op)}`
          : ""}
      </span>
    </NumberChip>
  ));
}
function Footnotes({ id, go }: { id: string; go: (page: number) => void }) {
  const [notes, setNotes] = useState<Awaited<
    ReturnType<typeof footnotes>
  > | null>();
  useEffect(() => {
    const controller = new AbortController();
    footnotes(id, controller.signal)
      .then((items) => {
        if (!controller.signal.aborted) setNotes(items);
      })
      .catch(() => {
        if (!controller.signal.aborted) setNotes(null);
      });
    return () => controller.abort();
  }, [id]);
  return (
    <section aria-label="Footnotes">
      <strong>Footnote references</strong>
      {notes === null ? (
        <p>Could not load footnotes. Reopen the source to retry.</p>
      ) : !notes ? (
        <p>Checking for footnotes…</p>
      ) : !notes.length ? (
        <p>No footnote found</p>
      ) : (
        notes.map(({
          marker,
          excerpt,
          pdf_page_index: index,
          note_title,
          relation_status,
          link_type,
        }) =>
          index == null || !excerpt ? (
            <p key={marker}>{marker} · no footnote found</p>
          ) : (
            <div key={`${marker}-${index}-${note_title ?? ""}`}>
              <button className="inspect" onClick={() => go(index + 1)}>
                {marker} · PDF page {index + 1} →
              </button>
              {note_title && <p className="sub">{note_title}</p>}
              <p className="sub">
                {relation_status === "topic_candidate" ||
                link_type === "section_topic_match"
                  ? "Topic match only — not a verified relationship"
                  : relation_status === "source_reference_verified"
                    ? "PDF reference verified — note contents not independently linked"
                    : "Indexed reference — not independent verification"}
              </p>
              <p className="sub">{excerpt}</p>
            </div>
          ),
        )
      )}
    </section>
  );
}

export function Trail({
  doc,
  docs,
  selection,
  choose,
  close,
}: {
  doc: Doc;
  docs?: Doc[];
  selection?: Selection;
  choose: (s: Selection) => void;
  close: () => void;
}) {
  const a = selection?.answer,
    index = selection?.index ?? 0,
    op = selection?.narrative ? undefined : a?.operands[index],
    narrative =
      selection?.narrative ??
      (!op && a?.narrative_claims?.length ? a.narrative_claims[0] : undefined);
  // A second click on the same chip must recenter after manual navigation.
  const cite = useMemo(() => {
    if (narrative) {
      return {
        document_id: narrative.document_id || doc.document_id,
        fact_id: narrative.disclosure_id,
        pdf_page_index: narrative.pdf_page_index,
        printed_page_number: narrative.printed_page_number ?? null,
        bbox: narrative.bbox,
        source_kind: "footnote" as const,
        section_id: narrative.section_id ?? null,
        restated: narrative.claim_type === "restatement",
      };
    }
    const cell = selection?.answer.citations[selection.index];
    return cell ? { ...cell } : undefined;
  }, [selection, narrative, doc.document_id]);
  const [previewDocId, setPreviewDocId] = useState<string>();
  const targetDocId = cite?.document_id ?? previewDocId;
  const activeDoc =
    (targetDocId && docs?.find((d) => d.document_id === targetDocId)) || doc;
  const firstStatementIndex = a
    ? a.operands.findIndex(
        (item) =>
          item.source_kind !== "footnote" && !item.fact_id.startsWith("d_"),
      )
    : -1;
  const [jump, setJump] = useState<{ selection?: Selection; page: number }>();
  const target = jump?.selection === selection ? jump : undefined;
  const [tab, setTab] = useState<{ selection?: Selection; index: number }>();
  const active =
    tab && tab.selection === selection
      ? tab.index
      : selection?.calculation
        ? 1
        : 0;
  return (
    <>
      <div className="sourceHeader">
        <FpIcon name="document" size={16} className="pdfIconAccent" />
        <strong>
          {activeDoc.company ? `${activeDoc.company} · ` : ""}
          {activeDoc.filename}
        </strong>
        {docs && docs.length > 1 && !cite && (
          <select
            aria-label="Preview report"
            className="sourceDocSelect"
            value={activeDoc.document_id}
            onChange={(e) => setPreviewDocId(e.target.value)}
          >
            {docs.map((d) => (
              <option key={d.document_id} value={d.document_id}>
                {d.company || d.filename}
              </option>
            ))}
          </select>
        )}
        <button className="close" aria-label="Close evidence" onClick={close}>
          <FpIcon name="close" size={18} />
        </button>
      </div>
      <Viewer
        key={activeDoc.document_id}
        id={activeDoc.document_id}
        citation={cite}
        jump={target}
      />
      <div className="tabs" role="tablist" aria-label="Source details">
        {tabs.map((t, i) => (
          <button
            role="tab"
            key={t}
            id={"tab" + i}
            aria-controls="detail"
            aria-selected={active === i}
            tabIndex={active === i ? 0 : -1}
            onClick={() => setTab({ selection, index: i })}
            onKeyDown={(e) => {
              const next = (
                {
                  ArrowRight: (i + 1) % 3,
                  ArrowLeft: (i + 2) % 3,
                  Home: 0,
                  End: 2,
                } as Record<string, number>
              )[e.key];
              if (next !== undefined) {
                e.preventDefault();
                setTab({ selection, index: next });
                document.getElementById("tab" + next)?.focus();
              }
            }}
          >
            {t}
          </button>
        ))}
      </div>
      <section
        key={`${active}-${op?.fact_id ?? narrative?.disclosure_id ?? "none"}`}
        id="detail"
        tabIndex={0}
        role="tabpanel"
        aria-labelledby={"tab" + active}
      >
        {!a || !cite || (!op && !narrative) ? (
          <p className="sub">
            Select a figure in an answer to inspect its source.
          </p>
        ) : active === 0 && narrative ? (
          <>
            <p className="factTitle">
              <span className="sourceTag">
                {narrative.claim_type.replaceAll("_", " ")}
              </span>{" "}
              {narrative.section_id ? `${narrative.section_id} · ` : ""}
              {narrative.note_title ||
                narrative.subsection_title ||
                narrative.source_section.toUpperCase()}
            </p>
            <p>{narrative.quote}</p>
            <p className="sub">
              {narrative.subsection_title
                ? `${narrative.subsection_title} · `
                : ""}
              {narrative.printed_page_number != null
                ? "Printed page " + narrative.printed_page_number
                : "PDF page " + (narrative.pdf_page_index + 1)}{" "}
              ·{" "}
              {narrative.verified
                ? "Verified verbatim against PDF span"
                : "Span unverified"}
            </p>
            {firstStatementIndex >= 0 && (
              <button
                className="inspect"
                onClick={() =>
                  choose({ answer: a, index: firstStatementIndex })
                }
              >
                Return to originating statement →
              </button>
            )}
            <button
              className="inspect"
              onClick={() => setTab({ selection, index: 2 })}
            >
              {a.checks.filter((c) => c.passed).length} of {a.checks.length}{" "}
              checks passed →
            </button>
          </>
        ) : active === 0 && op ? (
          <>
            <dl className="kvRows">
              <div className="kvRow">
                <dt>Reported value</dt>
                <dd className="tabular-nums">
                  {op.raw_text} {op.currency}
                  {op.fact_type === "per_share"
                    ? " per share"
                    : ((
                        {
                          1000000: " million",
                          10000000: " crore",
                          1000: " thousand",
                          1000000000: " billion",
                        } as Record<number, string>
                      )[op.scale] ?? "")}
                </dd>
              </div>
              <div className="kvRow">
                <dt>Source</dt>
                <dd>
                  {op.source_kind === "footnote" || op.fact_id.startsWith("d_")
                    ? `${op.note_title || "Note disclosure"}${op.subsection_title ? ` · ${op.subsection_title}` : ""}`
                    : ({
                        balance: "Balance sheet",
                        income: "Income statement",
                        cash_flow: "Cash flow statement",
                      }[op.statement ?? ""] ?? op.statement)}{" "}
                  ·{" "}
                  {cite.printed_page_number != null
                    ? "Printed page " + cite.printed_page_number
                    : "PDF page " + (cite.pdf_page_index + 1)}
                </dd>
              </div>
              <div className="kvRow">
                <dt>Verification</dt>
                <dd>
                  <button
                    className="kvVerifyLink"
                    onClick={() => setTab({ selection, index: 2 })}
                  >
                    {a.checks.filter((c) => c.passed).length} of{" "}
                    {a.checks.length} checks passed
                  </button>
                </dd>
              </div>
            </dl>
            <p className="sub">
              <span className="sourceTag">{operandSourceTag(op)}</span>{" "}
              {name(op)} · {op.period} · Raw text “{op.raw_text}”
            </p>
            {(op.source_kind === "footnote" || op.fact_id.startsWith("d_")) &&
              firstStatementIndex >= 0 && (
                <button
                  className="inspect"
                  onClick={() =>
                    choose({ answer: a, index: firstStatementIndex })
                  }
                >
                  Return to originating statement →
                </button>
              )}
            {target && selection && (
              <button
                className="inspect"
                onClick={() => choose({ ...selection, calculation: false })}
              >
                Return to cited cell
              </button>
            )}
            <Footnotes
              key={op.fact_id}
              id={op.fact_id}
              go={(page) => setJump({ selection, page })}
            />
          </>
        ) : active === 1 ? (
          <>
            <strong>
              {a.formula ? "Calculation inputs" : "Direct lookup"}
            </strong>
            <ol>
              {a.operands.map((item) => (
                <li key={item.fact_id}>
                  {item.company && (
                    <span className="sourceTag">{item.company}</span>
                  )}{" "}
                  <span className="sourceTag">{operandSourceTag(item)}</span>{" "}
                  {name(item)} · {item.period} · {item.raw_text} ×{" "}
                  {item.scale.toLocaleString("en-US")} = {baseAmount(item)}{" "}
                  {item.currency}
                  {item.fact_type === "per_share" ? " per share" : ""}
                </li>
              ))}
            </ol>
            <div className="inputs">{chips(a, choose, selection)}</div>
            {a.steps && a.steps.length > 0 && (
              <>
                <strong>Intermediate steps</strong>
                <ol className="calcSteps">
                  {a.steps.map((step) => (
                    <li key={step.step_id}>
                      <span className="stepId">
                        {step.step_id.toUpperCase()}
                      </span>{" "}
                      <span>{step.label}</span> ={" "}
                      <strong className="tabular-nums">
                        {formatStepValue(
                          step.value,
                          step.unit,
                          step.result_type,
                          dominantMonetaryScale(a.operands),
                        )}
                      </strong>{" "}
                      <span className="sub tabular-nums">
                        (exact: {step.value}
                        {step.unit ? ` ${step.unit}` : ""})
                      </span>
                    </li>
                  ))}
                </ol>
              </>
            )}
            {a.formula && <p>{formula(a)}</p>}
            <p>{a.answer.replace(" (percentage)", "")}</p>
            {a.result && (
              <p className="sub tabular-nums">
                Exact verified result: {a.result.value} {a.result.unit}
              </p>
            )}
          </>
        ) : (
          <>
            <p className="sub">
              Answer checks ·{" "}
              {op
                ? `${name(op)} · ${op.period}`
                : narrative?.note_title ||
                  narrative?.source_section.toUpperCase()}
            </p>
            {a.checks.map((c) => (
              <div className="check" key={c.name}>
                {c.passed ? (
                  <span className="checkPassIcon" aria-label="Pass">
                    <FpIcon name="verified" size={16} />
                  </span>
                ) : (
                  <span className="checkFailIcon" aria-label="Fail">
                    <FpIcon name="close" size={16} />
                  </span>
                )}
                <div>
                  <strong>{c.name.replaceAll("_", " ")}</strong>
                  <p>{c.detail}</p>
                </div>
              </div>
            ))}
          </>
        )}
      </section>
    </>
  );
}

export function Source({
  doc,
  docs,
  selection,
  choose,
  close,
  children,
}: {
  doc: Doc;
  docs?: Doc[];
  selection?: Selection;
  choose: (s: Selection) => void;
  close: () => void;
  children?: React.ReactNode;
}) {
  const panel = useRef<HTMLDialogElement>(null);
  const [expanded, expand] = useState(false);
  useEffect(() => {
    const dialog = panel.current!;
    const trigger = document.activeElement;
    dialog.showModal();
    return () => {
      dialog.close();
      if (trigger instanceof HTMLElement)
        trigger.focus({ preventScroll: true });
    };
  }, []);
  const answer = selection?.answer;
  const item = answer?.operands[selection?.index ?? 0];
  return (
    <dialog
      ref={panel}
      aria-label="Source view"
      className={expanded ? "source expanded" : "source"}
      onCancel={(e) => {
        e.preventDefault();
        if (expanded) expand(false);
        else close();
      }}
    >
      <div className="summary">
        <button className="sourceReturn" onClick={close}>
          <FpIcon name="back" size={18} />{" "}
          {children ? "Back to answer" : "Back to statements"}
        </button>
        {children ??
          (answer && item ? (
            <>
              <p className="sub">
                {item.metric_raw} · {item.period}
              </p>
              <h2>{answer.answer.replace(" (percentage)", "")}</h2>
              {answer.formula && <p>{formula(answer)}</p>}
              <div className="inputs">{chips(answer, choose, selection)}</div>
            </>
          ) : (
            <h2>{doc.filename}</h2>
          ))}
      </div>
      <div className="trail">
        <button
          className="expand"
          aria-pressed={expanded}
          onClick={() => expand(!expanded)}
        >
          {expanded ? "Collapse" : "Expand"}
        </button>
        <Trail
          doc={doc}
          docs={docs}
          selection={selection}
          choose={choose}
          close={close}
        />
      </div>
    </dialog>
  );
}
