"use client";
import { useRef, useEffect, useState } from "react";
import {
  ArrowUp,
  ArrowUpRight,
  MessagesSquare,
  GripVertical,
  FileText,
} from "lucide-react";
import { ask, explain, mock, storage, type Answer, type Doc } from "@/lib/api";
import { useReports } from "@/lib/reports";
import { EmptyState, NumberChip, StatusBadge } from "@/components/evidence";
import { chips, Trail, formula, type Selection } from "@/components/trail";

const starters = [
  "What was net income in FY2026?",
  "What were total assets in FY2026?",
  "What was operating cash flow in FY2026?",
  "What was diluted EPS in FY2026?",
  "What was operating margin in FY2026?",
  "What was revenue growth from FY2025 to FY2026?",
  "What was revenue?",
];
type Entry = { question: string; answer: Answer };
function Response({
  entry,
  choose,
  selected,
  send,
}: {
  entry: Entry;
  choose: (s: Selection) => void;
  selected?: Selection;
  send: (q: string) => void;
}) {
  const { answer: a, question } = entry;
  const value = a.answer.replace(" (percentage)", "");
  const split = a.result ? value.match(/^(.*? (?:was|were) )(.+)(\.)$/) : null;
  const years = a.clarification?.startsWith("Which period")
    ? a.clarification.match(/FY\d{4}/g)
    : [];
  return (
    <article className="reply">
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
      <p className="answer">
        {split ? (
          <>
            {split[1]}
            <NumberChip
              className="inlineValue"
              onClick={() =>
                choose({ answer: a, index: 0, calculation: !!a.formula })
              }
            >
              {split[2]}
            </NumberChip>
            .
          </>
        ) : (
          value
        )}
      </p>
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
      {a.operands.length > 0 && (
        <>
          <p className="sub expression">
            {a.formula ? formula(a) : "Source figure"}
          </p>
          <div className="inputs">{chips(a, choose, selected)}</div>
        </>
      )}
    </article>
  );
}
function Chat({ doc }: { doc: Doc }) {
  const [question, edit] = useState("");
  const key = storage + ".history." + doc.document_id;
  const [history, setHistory] = useState<Entry[]>(() =>
    JSON.parse(sessionStorage.getItem(key) || "[]"),
  );
  const [pending, setPending] = useState(""),
    [error, setError] = useState("");
  const [selected, setSelected] = useState<Selection>();
  const [width, resize] = useState(43);
  const [more, toggle] = useState(false);
  const split = useRef<HTMLDivElement>(null),
    scroll = useRef<HTMLDivElement>(null),
    panel = useRef<HTMLDialogElement>(null);
  function choose(s: Selection) {
    setSelected(s);
    if (window.matchMedia("(max-width:900px)").matches && !panel.current?.open)
      panel.current?.showModal();
  }
  useEffect(() => {
    const media = matchMedia("(max-width:900px)");
    const close = () => {
      panel.current?.close();
      if (!media.matches) panel.current?.show();
    };
    close();
    media.addEventListener("change", close);
    return () => media.removeEventListener("change", close);
  }, []);
  useEffect(() => {
    if (scroll.current) scroll.current.scrollTop = scroll.current.scrollHeight;
  }, [history, pending, error]);
  async function send(text: string) {
    const q = text.trim();
    if (pending || !q) return;
    toggle(false);
    edit("");
    setPending(q);
    setError("");
    try {
      const answer = await ask(doc.document_id, q);
      const next = [...history, { question: q, answer }];
      setHistory(next);
      sessionStorage.setItem(key, JSON.stringify(next));
    } catch (e) {
      setError(explain(e));
      edit(q);
    } finally {
      setPending("");
    }
  }
  function clamp(n: number) {
    resize(Math.max(34, Math.min(57, n)));
  }
  return (
    <div className="split" ref={split}>
      <section
        className="chat"
        style={{ flexBasis: width + "%" }}
        aria-label="Conversation"
      >
        <div className="conversation" ref={scroll}>
          {!history.length && !pending && (
            <div className="welcome">
              <MessagesSquare size={24} />
              <h2>Ask about this report</h2>
              <p className="sub">
                Choose a question or write your own. Select a figure to see the
                source.
              </p>
            </div>
          )}
          {history.map((entry, i) => (
            <Response
              key={i}
              entry={entry}
              choose={choose}
              selected={selected}
              send={send}
            />
          ))}
          {pending && (
            <div role="status">
              <p className="question">{pending}</p>Checking the report…
            </div>
          )}
          {error && <p role="alert">{error}</p>}
          {(!history.length || more) && !pending && (
            <div className="suggestions">
              {starters.map((q) => (
                <button key={q} onClick={() => send(q)}>
                  {q}
                  <ArrowUpRight size={15} />
                </button>
              ))}
            </div>
          )}
        </div>
        {history.length > 0 && (
          <button
            className="suggest"
            onClick={() => {
              toggle(!more);
              requestAnimationFrame(() =>
                scroll.current?.scrollTo(0, scroll.current.scrollHeight),
              );
            }}
          >
            {more ? "Hide suggestions" : "Suggested questions"}
          </button>
        )}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void send(question);
          }}
        >
          <textarea
            aria-label="Question"
            placeholder="Ask about this report…"
            rows={2}
            maxLength={500}
            value={question}
            onChange={(e) => edit(e.target.value)}
            onKeyDown={(e) => {
              if (
                e.key === "Enter" &&
                !e.shiftKey &&
                !e.nativeEvent.isComposing
              ) {
                e.preventDefault();
                void send(question);
              }
            }}
          />
          <button
            aria-label="Ask question"
            disabled={!!pending || !question.trim()}
          >
            <ArrowUp size={19} />
          </button>
        </form>
      </section>
      <div
        className="divider"
        role="separator"
        aria-label="Resize conversation"
        aria-valuenow={Math.round(width)}
        aria-valuemin={34}
        aria-valuemax={57}
        aria-orientation="vertical"
        tabIndex={0}
        onPointerDown={(e) => e.currentTarget.setPointerCapture(e.pointerId)}
        onPointerMove={(e) => {
          const box = split.current?.getBoundingClientRect();
          if (box && e.currentTarget.hasPointerCapture(e.pointerId))
            clamp(((e.clientX - box.left) / box.width) * 100);
        }}
        onKeyDown={(e) => {
          if (e.key === "ArrowLeft") clamp(width - 2);
          if (e.key === "ArrowRight") clamp(width + 2);
        }}
      >
        <GripVertical size={15} />
      </div>
      <dialog ref={panel} className="trail" aria-label="Evidence trail">
        <Trail
          doc={doc}
          selection={selected}
          choose={choose}
          close={() => panel.current?.close()}
        />
      </dialog>
    </div>
  );
}

export default function Analyst() {
  const { docs, error, select, current, reload } = useReports();
  return (
    <div className="analyst">
      <header>
        <h1>Analyst</h1>
        {mock && <small>Recorded mode</small>}
        {docs?.length ? (
          <label>
            <FileText size={16} />
            <select
              aria-label="Selected report"
              value={current?.document_id || ""}
              onChange={(e) => select(e.target.value)}
            >
              <option disabled value="">
                Select report
              </option>
              {docs.map((d) => (
                <option key={d.document_id} value={d.document_id}>
                  {d.filename}
                </option>
              ))}
            </select>
          </label>
        ) : null}
      </header>
      {error ? (
        <p role="alert">
          {error} <button onClick={reload}>Retry</button>
        </p>
      ) : !docs ? (
        <p role="status">Loading reports…</p>
      ) : current?.status === "ready" ? (
        <Chat key={current.document_id} doc={current} />
      ) : (
        <EmptyState
          title={current ? "Report " + current.status : "No report selected"}
          description="Choose a ready report in the library to ask questions."
          showLibrary
        />
      )}
    </div>
  );
}
