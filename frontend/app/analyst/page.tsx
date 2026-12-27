"use client";
import { useEffect, useState, createContext, useContext } from "react";
import Link from "next/link";
import { FpIcon } from "@/components/fp-icon";
import {
  ask,
  explain,
  mock,
  storage,
  filingFacts,
  type Answer,
  type Doc,
} from "@/lib/api";
import { ComparePicker, ReportSwitcher } from "@/components/report-picker";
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
import { History } from "@/components/history";
import { accountMode } from "@/lib/account";
const Scope = createContext("");
const Suggestions = createContext<string[]>([]);
type Entry = { question: string; answer: Answer };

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
function toggleSavedAnswer(
  question: string,
  answer: Answer,
  scope: string,
): boolean {
  try {
    const raw = sessionStorage.getItem("finproof.savedAnswers");
    const list: Array<{
      id: string;
      question: string;
      answer: string;
      status: string;
      document_id?: string;
      saved_at: string;
    }> = raw ? JSON.parse(raw) : [];
    const valueText = answer.answer.replace(" (percentage)", "");
    const id = `${scope}::${question}::${valueText}`;
    const exists = list.some((item) => item.id === id);
    const next = exists
      ? list.filter((item) => item.id !== id)
      : [
          {
            id,
            question,
            answer: valueText,
            status: answer.status,
            document_id:
              answer.operands[0]?.document_id ??
              (scope.startsWith("compare.") ? undefined : scope),
            scope,
            saved_at: new Date().toISOString(),
          },
          ...list.slice(0, 49),
        ];
    sessionStorage.setItem("finproof.savedAnswers", JSON.stringify(next));
    return !exists;
  } catch {
    return false;
  }
}

function isAnswerSaved(
  question: string,
  answer: Answer,
  scope: string,
): boolean {
  try {
    const raw = sessionStorage.getItem("finproof.savedAnswers");
    if (!raw) return false;
    const list: Array<{ id: string }> = JSON.parse(raw);
    const valueText = answer.answer.replace(" (percentage)", "");
    return list.some(
      (item) => item.id === `${scope}::${question}::${valueText}`,
    );
  } catch {
    return false;
  }
}

function Response({
  entry,
  choose,
  send,
}: {
  entry: Entry;
  choose: (s: Selection) => void;
  send: (q: string) => void;
}) {
  const starters = useContext(Suggestions);
  const scope = useContext(Scope);
  const { answer: a, question } = entry;
  const [saved, setSaved] = useState(() => isAnswerSaved(question, a, scope));
  const code = a.python_code ?? null;
  const value = a.answer.replace(" (percentage)", "");
  const split = a.result
    ? value.match(/^(.*? (?:was|were) )(.+?)\.(?= |$)(.*)$/)
    : null;
  const years = a.clarification?.startsWith("Which period")
    ? a.clarification.match(/FY\d{4}/g)
    : [];
  const primaryOp = a.operands[0];
  const primaryCite = a.citations[0];
  const primaryStmtLabel = primaryOp
    ? primaryOp.source_kind === "footnote" || primaryOp.fact_id.startsWith("d_")
      ? primaryOp.note_title ||
        (primaryOp.note_number ? `Note ${primaryOp.note_number}` : "Footnote")
      : ({
          balance: "Balance sheet",
          income: "Income statement",
          cash_flow: "Cash flow statement",
        }[primaryOp.statement ?? ""] ??
        primaryOp.statement ??
        "Financial statement")
    : undefined;
  const narrativeStatus = a.narrative_status ?? "not_requested";
  const narrativeClaims = a.narrative_claims ?? [];
  const showNarrativeSection = narrativeStatus !== "not_requested";
  const isPureNarrative = a.operands.length === 0 && narrativeClaims.length > 0;
  return (
    <article className="reply">
      <div className="byline">
        <p className="question">{question}</p>
      </div>
      <div className="answerLayout">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src="/brand/finproof-mark-color.svg"
          alt=""
          width={28}
          height={28}
          className="answerMark"
          aria-hidden
        />
        <div className="answerBody">
          <div className="answerTopRow">
            {a.parsed.needs_clarification ? (
              <span className="clarifyBadge">One more detail</span>
            ) : (
              <StatusBadge
                status={
                  a.status === "verified"
                    ? "verified"
                    : a.status === "verified_with_caveats"
                      ? "caveats"
                      : "insufficient"
                }
              />
            )}
            {!a.clarification && (
              <button
                type="button"
                className={saved ? "bookmarkBtn saved" : "bookmarkBtn"}
                aria-pressed={saved}
                aria-label={saved ? "Remove saved answer" : "Save answer"}
                title={saved ? "Saved to Library" : "Save answer"}
                onClick={() => setSaved(toggleSavedAnswer(question, a, scope))}
              >
                <FpIcon name="bookmark" size={18} />
              </button>
            )}
          </div>
          <p className="answer">
            {split ? (
              <>
                <button
                  className="inlineValue"
                  aria-label={split[2] + ", view source"}
                  onClick={() =>
                    choose({ answer: a, index: 0, calculation: !!a.formula })
                  }
                >
                  {split[2]}
                </button>
                <span className="sr-only">.</span>
                <span className="context">
                  {split[1].replace(/\s+(?:was|were)\s*$/i, "").trim()}.
                </span>
                {split[3] && <span className="sub block">{split[3]}</span>}
              </>
            ) : (
              value
            )}
          </p>
          {primaryOp && primaryCite && (
            <button
              type="button"
              className="answerSourceLink"
              onClick={() => choose({ answer: a, index: 0 })}
            >
              <span>
                {primaryStmtLabel} · PDF page {primaryCite.pdf_page_index + 1}
              </span>
              <FpIcon name="open-source" size={15} />
            </button>
          )}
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
                <details className="pythonAccordion">
                  <summary>
                    <span>Show server-executed Python</span>
                    <FpIcon name="expand-more" size={16} />
                  </summary>
                  <p className="sub my-2">
                    This exact code was generated and executed on the server in a restricted Python runtime, then cross-checked against the FinProof calculation engine. Output unit:{" "}
                    {a.result?.unit === "pp"
                      ? "percentage points (pp)"
                      : a.result?.unit}
                    .
                  </p>
                  <p className="sub my-2">
                    Server execution:{" "}
                    {a.python_replay_status === "matched"
                      ? "matched the calculation engine"
                      : a.python_replay_status === "mismatch"
                        ? "mismatch — result withheld"
                        : "execution failed — result withheld"}
                  </p>
                  <pre
                    className="max-w-full overflow-x-auto bg-muted p-3"
                    tabIndex={0}
                    aria-label="Python calculation"
                  >
                    <code>{code}</code>
                  </pre>
                  <p className="sub my-2">Exact server stdout:</p>
                  <pre
                    className="max-w-full overflow-x-auto bg-muted p-3"
                    aria-label="Python execution output"
                  >
                    <code>{a.python_output ?? "No numeric output"}</code>
                  </pre>
                  <p className="sub my-2">
                    Output unit: {a.result?.unit ?? "unverified"}
                  </p>
                  <a
                    className="inline-flex min-h-12 items-center underline underline-offset-4"
                    download="finproof-calculation.py"
                    href={
                      "data:text/plain;charset=utf-8," +
                      encodeURIComponent(code)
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
                    <FpIcon name="open-source" size={16} />
                  </button>
                ))}
              </div>
            )
          )}
          {showNarrativeSection && (
            <section className="narrativeBox" aria-label="Narrative disclosure">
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
                          {claim.legal_qualifiers &&
                          claim.legal_qualifiers.length > 0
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
                a.narrative_answer && (
                  <p className="sub">{a.narrative_answer}</p>
                )
              )}
            </section>
          )}
        </div>
      </div>
    </article>
  );
}
function Chat({ doc, docs }: { doc: Doc; docs: Doc[] }) {
  const isCompare = docs.length > 1;
  const sessionScopeKey = isCompare
    ? "compare." + [...docs.map((d) => d.document_id)].sort().join(",")
    : doc.document_id;
  const [starters, setStarters] = useState<string[]>([]);
  const [periods, setPeriods] = useState<string[]>([]);
  const [suggestionError, setSuggestionError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    filingFacts(doc.document_id, controller.signal)
      .then((data) => {
        if (!controller.signal.aborted) {
          setStarters(questions(data));
          setPeriods(data.periods);
        }
      })
      .catch((e) => {
        if (!controller.signal.aborted) setSuggestionError(explain(e));
      });
    return () => controller.abort();
  }, [doc.document_id]);
  const company = doc.company.trim().replace(/,? (inc\.?|corporation)$/i, "");

  const [question, edit] = useState("");
  const [history, setHistory] = useState<Entry[]>(() =>
    JSON.parse(
      accountMode
        ? "[]"
        : sessionStorage.getItem(storage + ".history." + sessionScopeKey) ||
            "[]",
    ),
  );
  const [pending, setPending] = useState(""),
    [error, setError] = useState("");
  const [source, open] = useState<{ entry?: Entry; selection?: Selection }>();

  const latest = history.at(-1);
  async function send(text: string) {
    const q = text.trim();
    if (!q || pending) return;
    setPending(q);
    requestAnimationFrame(() =>
      document
        .querySelector(".analyst .skeleton")
        ?.scrollIntoView({ block: "nearest" }),
    );
    edit("");
    setError("");

    try {
      const target = isCompare
        ? docs.map((d) => d.document_id)
        : doc.document_id;
      const answer = await ask(target, q);
      const next = [...history, { question: q, answer }];
      setHistory(next);
      if (!accountMode)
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
    <Scope.Provider value={sessionScopeKey}>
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
              : `${company || doc.filename}${doc.form ? ` / ${doc.form.toUpperCase()}` : ""}${
                  periods.length
                    ? " / " +
                      [...periods]
                        .reverse()
                        .filter((_, i) => i === 0 || i === periods.length - 1)
                        .join(" – ")
                    : doc.fiscal_year
                      ? ` / ${doc.fiscal_year}`
                      : ""
                }`}
          </span>
          <div className="filing">
            <FpIcon name="document" size={15} />
            <button onClick={() => open({})}>
              {isCompare ? `View sources (${docs.length})` : "View source"}
            </button>
            {mock && " · Precomputed results"}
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
          {!isCompare && company ? (
            <span className="shortLabel">
              Ask {company}’s {doc.form || "report"}
            </span>
          ) : null}
          <span className={!isCompare && company ? "wideLabel" : undefined}>
            {isCompare
              ? `Compare across ${docs.length} selected filings.`
              : company
                ? `Ask about ${company}’s financials`
                : "Ask about this annual report."}
          </span>
        </h1>
        <p className="askScope sub">
          Explore the income statement, balance sheet and cash flow statement.
        </p>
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
            <FpIcon name="arrow-up" size={20} />
          </button>
        </form>
        {error && (
          <div role="alert" className="askFailure">
            <strong>Answer unavailable</strong>
            <p>{error}</p>
            <button
              className="primaryBtn"
              disabled={!question.trim()}
              onClick={() => send(question)}
            >
              Try again
            </button>
            <button
              onClick={() => {
                setError("");
                document
                  .querySelector<HTMLInputElement>(".analyst form input")
                  ?.focus();
              }}
            >
              Edit question
            </button>
          </div>
        )}
        <div aria-live="polite">
          {pending ? (
            <div role="status" className="skeleton">
              <p>{pending}</p>
              <span className="checkingLabel">Checking the filing…</span>
              <span className="checkDescription">
                Matching the reported value to its source in the PDF.
              </span>
            </div>
          ) : (
            !error &&
            latest && (
              <Response
                key={history.length}
                entry={latest}

                choose={(selection) => open({ entry: latest, selection })}
                send={send}
              />
            )
          )}
        </div>
        {!pending && !error && (
          <>
            {suggestionError && <p role="alert">{suggestionError}</p>}
            {starters.length > 0 && (
              <details
                className="suggestions"
                open={false}
                key={history.length}
              >
                <summary>
                  {latest ? "Suggested questions" : "Try a question"}
                </summary>
                {starters.map((q) => (
                  <button key={q} onClick={() => send(q)}>
                    {q}
                    <FpIcon name="open-source" size={16} />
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
        {!latest && !pending && !error && (
          <div className="askHint">
            <span className="hintLogo" aria-hidden />
            <strong>Choose a metric and a fiscal year.</strong>
            <p>Answers link back to the filing.</p>
          </div>
        )}
        {latest?.answer.clarification && !pending && !error && (
          <button
            className="editQuestion"
            onClick={() => {
              edit(latest.question);
              document
                .querySelector<HTMLInputElement>(".analyst form input")
                ?.focus();
            }}
          >
            Edit question
          </button>
        )}
        {accountMode && !doc.is_sample && <History id={doc.document_id} />}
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
    </Scope.Provider>
  );
}
export default function Analyst() {
  const reports = useReports();
  const { current, compareDocs, error, reload, progress } = reports;
  if (!current)
    return (
      <section className="blankState emptyAsk">
        <FpIcon name="chat" size={56} />
        <h1>Ask a question</h1>
        {error ? (
          <p role="alert">
            {error} <button onClick={reload}>Retry</button>
          </p>
        ) : !reports.docs ? (
          <p role="status">Loading reports…</p>
        ) : (
          <>
            <p className="sub">Select an annual report to ask questions about it.</p>
            <ReportSwitcher reports={reports} />
            <Link className="primaryBtn" href="/">
              Upload a report or open Apple’s 10-K{" "}
              <FpIcon name="continue" size={18} />
            </Link>
          </>
        )}
      </section>
    );
  const activeDocs = compareDocs.length >= 2 ? compareDocs : [current];
  const chatKey = activeDocs.map((d) => d.document_id).join(",");
  return (
    <div className="analyst">
      <div className="reportBar">
        {(reports.docs?.length ?? 0) > 1 && (
          <ReportSwitcher reports={reports} />
        )}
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
