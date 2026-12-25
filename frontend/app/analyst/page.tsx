"use client";
import { useEffect, useState, createContext, useContext } from "react";
import { ArrowUp, ArrowUpRight, FileText } from "lucide-react";
import {
  ask,
  explain,
  mock,
  storage,
  filingFacts,
  type Answer,
  type Doc,
} from "@/lib/api";
import {
  ComparePicker,
  ReportPicker,
  ReportSwitcher,
} from "@/components/report-picker";
import { calculationCode } from "@/lib/calculation-code";
import { questions, noFigures } from "@/lib/filing";
import { useReports } from "@/lib/reports";
import { EmptyState, StatusBadge } from "@/components/evidence";
import {
  Source,
  dominantMonetaryScale,
  formatStepValue,
  name,
  operandSourceTag,
  type Selection,
} from "@/components/trail";
const Suggestions = createContext<string[]>([]);
type Entry = { question: string; answer: Answer };

// Interpolate fixed-point digits only for presentation. Always announce the final value.
function Figure({ value, animate }: { value: string; animate: boolean }) {
  const [frame, setFrame] = useState<string>();
  useEffect(() => {
    if (!animate || matchMedia("(prefers-reduced-motion: reduce)").matches)
      return;
    const digits = value.match(/[\d,]+(?:\.(\d+))?/);
    if (!digits) return;
    const places = digits[1]?.length ?? 0;
    const target = BigInt(digits[0].replace(/[.,]/g, ""));
    const start = performance.now();
    let id: number;
    function tick(now: number) {
      const t = Math.min(1, Math.max(0, (now - start) / 180));
      if (t === 1) {
        setFrame(undefined);
        return;
      }
      const n =
        (target * BigInt(Math.round((1 - (1 - t) ** 3) * 1000))) / 1000n;
      const s = n.toString().padStart(places + 1, "0");
      const whole = BigInt(s.slice(0, s.length - places)).toLocaleString(
        "en-US",
      );
      setFrame(
        value.replace(
          digits![0],
          whole + (places ? "." + s.slice(-places) : ""),
        ),
      );
      id = requestAnimationFrame(tick);
    }
    id = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(id);
  }, [value, animate]);
  return (
    <span className="count">
      <span style={{ visibility: frame ? "hidden" : "visible" }}>{value}</span>
      {frame && <span aria-hidden>{frame}</span>}
    </span>
  );
}
function Working({ a, choose }: { a: Answer; choose: (s: Selection) => void }) {
  const chips = a.operands.map((op, index) => (
    <span key={op.fact_id} className="workingOperand">
      <button
        className="chip"
        aria-label={name(op) + " " + op.period + " " + op.raw_text}
        onClick={() => choose({ answer: a, index })}
      >
        {op.raw_text}
      </button>
      <sup>
        <button
          aria-label={"Source " + (index + 1)}
          onClick={() => choose({ answer: a, index })}
        >
          [{index + 1}]
        </button>
      </sup>
    </span>
  ));
  const op = a.parsed.operation;
  const steps = a.steps ?? [];
  const multiDoc =
    new Set(a.operands.map((o) => o.document_id).filter(Boolean)).size > 1;
  if (op === "multi_hop" || a.operands.length > 2 || multiDoc) {
    return (
      <div className="working multiHopWorking">
        <div className="workingOperands">
          {chips.map((chip, index) => {
            const operand = a.operands[index];
            const tag = operandSourceTag(operand);
            return (
              <span key={operand.fact_id} className="operandTag">
                {multiDoc && operand.company && (
                  <span className="sourceTag">{operand.company}</span>
                )}{" "}
                {tag !== "Statement" && (
                  <span className="sourceTag">{tag}</span>
                )}{" "}
                {name(operand)} ({operand.period}): {chip}
              </span>
            );
          })}
        </div>
        {steps.length > 0 && (
          <details className="stepsDisclosure" open={steps.length > 1}>
            <summary>Calculation steps ({steps.length})</summary>
            <ol className="calcSteps">
              {steps.map((step) => (
                <li key={step.step_id}>
                  <span className="stepId">{step.step_id.toUpperCase()}</span>{" "}
                  <span>{step.label}</span> ={" "}
                  <strong className="tabular-nums">
                    {formatStepValue(
                      step.value,
                      step.unit,
                      step.result_type,
                      dominantMonetaryScale(a.operands),
                    )}
                  </strong>
                </li>
              ))}
            </ol>
          </details>
        )}
      </div>
    );
  }
  const [x, y] = chips;
  return (
    <div className="working">
      {op === "margin" ? (
        <>
          {x} ÷ {y} × 100
        </>
      ) : op === "percent_change" ? (
        <>
          ({x} − {y}) ÷ {y} × 100
        </>
      ) : op === "difference" ? (
        <>
          {x} − {y}
        </>
      ) : op === "cagr" ? (
        <>
          (({y} ÷ {x}) ^ (1 ÷ years) − 1) × 100
        </>
      ) : y ? (
        <>
          {x} ÷ {y}
        </>
      ) : (
        <>
          {a.operands[0].source_kind === "footnote" && (
            <span className="sourceTag">
              {operandSourceTag(a.operands[0])}{" "}
            </span>
          )}
          {a.operands[0].metric_raw} · {x}
        </>
      )}
    </div>
  );
}
function Response({
  entry,
  choose,
  send,
  animate = false,
}: {
  entry: Entry;
  choose: (s: Selection) => void;
  send: (q: string) => void;
  animate?: boolean;
}) {
  const starters = useContext(Suggestions);
  const { answer: a, question } = entry;
  const code = calculationCode(a);
  const value = a.answer.replace(" (percentage)", "");
  const split = a.result
    ? value.match(/^(.*? (?:was|were) )(.+?)\.(?= |$)(.*)$/)
    : null;
  const years = a.clarification?.startsWith("Which period")
    ? a.clarification.match(/FY\d{4}/g)
    : [];
  const narrativeStatus = a.narrative_status ?? "not_requested";
  const narrativeClaims = a.narrative_claims ?? [];
  const showNarrativeSection = narrativeStatus !== "not_requested";
  const isPureNarrative =
    a.operands.length === 0 && narrativeClaims.length > 0;
  return (
    <article className="reply">
      <div className="byline">
        <p className="question">{question}</p>
        <StatusBadge
          status={
            a.status === "verified"
              ? "verified"
              : a.status === "verified_with_caveats"
                ? "caveats"
                : "insufficient"
          }
        />
      </div>
      <p className="answer">
        {split ? (
          <>
            <span className="context">{split[1]}</span>
            <button
              className="inlineValue"
              aria-label={split[2] + ", view source"}
              onClick={() =>
                choose({ answer: a, index: 0, calculation: !!a.formula })
              }
            >
              <Figure value={split[2]} animate={animate} />
            </button>
            <span className="sr-only">.</span>
            {split[3] && <span className="sub block">{split[3]}</span>}
          </>
        ) : (
          value
        )}
      </p>
      {a.compatibility_notes && a.compatibility_notes.length > 0 && (
        <p className="compatNote sub" role="note">
          {a.compatibility_notes.join(" ")}
        </p>
      )}
      {a.restatement_notices &&
        a.restatement_notices.filter(
          (n) => !(a.compatibility_notes ?? []).includes(n),
        ).length > 0 && (
          <p className="compatNote sub" role="note">
            {a.restatement_notices
              .filter((n) => !(a.compatibility_notes ?? []).includes(n))
              .join(" ")}
          </p>
        )}
      {a.legal_disclaimer && (
        <p className="compatNote sub" role="note">
          {a.legal_disclaimer}
        </p>
      )}
      {years?.map((year) => (
        <button
          className="year"
          key={year}
          onClick={() =>
            send(question.replace(/\?$/, "") + " in " + year + "?")
          }
        >
          {year}
        </button>
      ))}
      {a.operands.length > 0 ? (
        <>
          <Working a={a} choose={choose} />
          {code && (
            <details className="my-3 min-w-0 text-sm">
              <summary className="cursor-pointer underline underline-offset-4">
                Show Python calculation
              </summary>
              <p className="sub my-2">
                Inputs follow the source buttons in order. Output unit is{" "}
                {a.result?.unit === "pp"
                  ? "percentage points (pp)"
                  : a.result?.unit}
                .
              </p>
              <pre
                className="max-w-full overflow-x-auto bg-muted p-3"
                tabIndex={0}
                aria-label="Python calculation"
              >
                <code>{code}</code>
              </pre>
              <a
                className="inline-flex min-h-12 items-center underline underline-offset-4"
                download="finproof-calculation.py"
                href={
                  "data:text/plain;charset=utf-8," + encodeURIComponent(code)
                }
              >
                Download Python calculation
              </a>
            </details>
          )}
        </>
      ) : (
        !isPureNarrative &&
        !years?.length &&
        starters.length > 0 && (
          <div className="suggestions">
            <p className="sub">What you could ask instead</p>
            {starters.slice(0, 2).map((q) => (
              <button key={q} onClick={() => send(q)}>
                {q}
                <ArrowUpRight size={16} />
              </button>
            ))}
          </div>
        )
      )}
      {showNarrativeSection && (
        <section
          className="narrativeBox"
          aria-label="Narrative disclosure"
        >
          <div className="narrativeHeader">
            <strong>Narrative disclosure</strong>
            <span className="sourceTag">
              {narrativeStatus === "supported"
                ? "Source-backed narrative"
                : narrativeStatus === "unavailable"
                  ? "No disclosure found"
                  : "Unverified disclosure"}
            </span>
          </div>
          {narrativeClaims.length > 0 ? (
            <ul className="narrativeClaims">
              {narrativeClaims.map((claim) => (
                <li key={claim.claim_id} className="narrativeClaim">
                  <div className="narrativeMeta">
                    <span>
                      {claim.section_id ? `${claim.section_id} · ` : ""}
                      {claim.note_title ||
                        claim.subsection_title ||
                        claim.source_section.toUpperCase()}
                      {claim.subsection_title && claim.note_title
                        ? ` · ${claim.subsection_title}`
                        : ""}
                      {claim.legal_qualifiers && claim.legal_qualifiers.length > 0
                        ? ` · qualifiers: ${claim.legal_qualifiers.join(", ")}`
                        : ""}
                    </span>
                    <button
                      className="inspect"
                      onClick={() =>
                        choose({ answer: a, index: 0, narrative: claim })
                      }
                    >
                      {claim.printed_page_number != null
                        ? `p.${claim.printed_page_number}`
                        : `PDF p.${claim.pdf_page_index + 1}`}{" "}
                      · Inspect passage →
                    </button>
                  </div>
                  <blockquote>“{claim.quote}”</blockquote>
                </li>
              ))}
            </ul>
          ) : (
            a.narrative_answer && <p className="sub">{a.narrative_answer}</p>
          )}
        </section>
      )}
    </article>
  );
}
function Chat({ doc, docs }: { doc: Doc; docs: Doc[] }) {
  const isCompare = docs.length > 1;
  const sessionScopeKey = isCompare
    ? "compare." +
      [...docs.map((d) => d.document_id)].sort().join(",")
    : doc.document_id;
  const [starters, setStarters] = useState<string[]>([]);
  const [suggestionError, setSuggestionError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    filingFacts(doc.document_id, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) setStarters(questions(data));
      })
      .catch((e) => {
        if (!controller.signal.aborted) setSuggestionError(explain(e));
      });
    return () => controller.abort();
  }, [doc.document_id]);
  const company = doc.company.trim().replace(/,? (inc\.?|corporation)$/i, "");
  const subject = doc.form?.trim() || "annual report";
  const [question, edit] = useState("");
  const [history, setHistory] = useState<Entry[]>(() =>
    JSON.parse(
      sessionStorage.getItem(storage + ".history." + sessionScopeKey) || "[]",
    ),
  );
  const [pending, setPending] = useState(""),
    [error, setError] = useState("");
  const [source, open] = useState<{ entry?: Entry; selection?: Selection }>();
  const [fresh, reveal] = useState(false);
  const latest = history.at(-1);
  async function send(text: string) {
    const q = text.trim();
    if (!q || pending) return;
    setPending(q);
    edit("");
    setError("");
    reveal(false);
    try {
      const target = isCompare ? docs.map((d) => d.document_id) : doc.document_id;
      const answer = await ask(target, q);
      const next = [...history, { question: q, answer }];
      setHistory(next);
      reveal(true);
      sessionStorage.setItem(
        storage + ".history." + sessionScopeKey,
        JSON.stringify(next),
      );
    } catch (e) {
      setError(explain(e));
      edit(q);
    } finally {
      setPending("");
    }
  }
  return (
    <Suggestions.Provider value={starters}>
      <div className="analystMetaRow">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src="/brand/finproof-mark-color.svg"
          alt=""
          width={28}
          height={28}
          className="analystMark"
          aria-hidden
        />
        <span className="analystEyebrow">
          {isCompare
            ? `${docs.length} filings selected`
            : `${company || doc.filename}${doc.form ? ` / ${doc.form.toUpperCase()}` : ""}${doc.fiscal_year ? ` / ${doc.fiscal_year}` : ""}`}
        </span>
        <div className="filing">
          <FileText size={15} aria-hidden />
          <button onClick={() => open({})}>
            {isCompare ? `View sources (${docs.length})` : "View source"}
          </button>
          {mock && " · Recorded demo data"}
        </div>
      </div>
      {isCompare && (
        <ul className="compareBadges" aria-label="Selected filings">
          {docs.map((d) => (
            <li key={d.document_id} className="compareBadge">
              <strong>{d.company || d.filename}</strong>
              <span className="sub">
                {d.fiscal_year ? ` · ${d.fiscal_year}` : ""}
                {d.currency ? ` · ${d.currency}` : ""}
                {d.accounting_basis && d.accounting_basis !== "unspecified"
                  ? ` · ${d.accounting_basis}`
                  : ""}
              </span>
            </li>
          ))}
        </ul>
      )}
      <h1>
        {isCompare
          ? `Compare across ${docs.length} selected filings.`
          : company
            ? `Ask ${company}'s ${subject} anything.`
            : "Ask about this annual report."}
      </h1>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void send(question);
        }}
      >
        <input
          aria-label="Question"
          placeholder="Ask a financial question…"
          maxLength={500}
          value={question}
          onChange={(e) => edit(e.target.value)}
        />
        <button
          aria-label="Ask question"
          disabled={!!pending || !question.trim()}
        >
          <ArrowUp size={23} />
        </button>
      </form>
      {error && (
        <p role="alert">
          {error} <button onClick={() => send(question)}>Retry</button>
        </p>
      )}
      <div aria-live="polite">
        {pending ? (
          <div role="status" className="skeleton">
            <p>{pending}</p>
            <span className="sr-only">Checking the filing…</span>
            <i />
            <i />
            <i />
          </div>
        ) : (
          latest && (
            <Response
              key={history.length}
              entry={latest}
              animate={fresh}
              choose={(selection) => open({ entry: latest, selection })}
              send={send}
            />
          )
        )}
      </div>
      {!pending && (
        <>
          {suggestionError && <p role="alert">{suggestionError}</p>}
          {starters.length > 0 && (
            <details
              className="suggestions"
              open={!latest}
              key={history.length}
            >
              <summary>
                {latest ? "Suggested questions" : "Try a question"}
              </summary>
              {starters.map((q) => (
                <button key={q} onClick={() => send(q)}>
                  {q}
                  <ArrowUpRight size={16} />
                </button>
              ))}
            </details>
          )}
          {history.length > 1 && (
            <details>
              <summary>Earlier questions</summary>
              {history
                .slice(0, -1)
                .reverse()
                .map((entry, i) => (
                  <Response
                    key={i}
                    entry={entry}
                    choose={(selection) => open({ entry, selection })}
                    send={send}
                  />
                ))}
            </details>
          )}
        </>
      )}
      {source && doc && (
        <Source
          doc={doc}
          docs={docs}
          selection={source.selection}
          choose={(selection) => open({ ...source, selection })}
          close={() => open(undefined)}
        >
          {source.entry && (
            <Response
              entry={source.entry}
              choose={(selection) => open({ ...source, selection })}
              send={send}
            />
          )}
        </Source>
      )}
    </Suggestions.Provider>
  );
}
export default function Analyst() {
  const reports = useReports();
  const { current, compareDocs, error, reload, progress } = reports;
  if (!current)
    return (
      <div className="analyst analystWelcome">
        <ReportPicker reports={reports} />
      </div>
    );
  const activeDocs = compareDocs.length >= 2 ? compareDocs : [current];
  const chatKey = activeDocs.map((d) => d.document_id).join(",");
  return (
    <div className="analyst">
      <div className="reportBar">
        <ReportSwitcher reports={reports} />
        <ComparePicker reports={reports} />
      </div>
      {error ? (
        <p role="alert">
          {error} <button onClick={reload}>Retry</button>
        </p>
      ) : current.status === "ready" && current.has_facts === false ? (
        <EmptyState
          title="No statement figures available"
          description={noFigures}
          showLibrary
        />
      ) : current.status === "ready" ? (
        <Chat key={chatKey} doc={current} docs={activeDocs} />
      ) : (
        <EmptyState
          title={"Report " + current.status}
          description={
            progress[current.document_id]?.error ||
            "Check progress in the library."
          }
          showLibrary
        />
      )}
    </div>
  );
}
