"use client";
import { useRef, useState } from "react";
import {
  mock,
  storage,
  type Answer,
  sharedDemo,
  remove,
  explain,
  type Doc,
} from "@/lib/api";
import { noFigures } from "@/lib/filing";
import { useReports } from "@/lib/reports";
import { useSavedView } from "@/components/rail";
import { Source, type Selection } from "@/components/trail";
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
  scope?: string;
  saved_at: string;
};

const SAVED_KEY = "finproof.savedAnswers";

export default function Library() {
  const savedView = useSavedView();
  const dialog = useRef<HTMLDialogElement>(null);
  const [removing, setRemoving] = useState<Doc>();
  const [deleting, setDeleting] = useState(false);
  const reports = useReports();
  const { docs, error, progress, selected, select, reload } = reports;
  const [evidence, setEvidence] = useState<{
    docs: Doc[];
    selection: Selection;
    item: SavedItem;
  }>();
  function inspect(item: SavedItem) {
    setMessage("");
    try {
      const scope = item.scope || item.document_id;
      if (!scope) throw Error();
      const entries = JSON.parse(
        sessionStorage.getItem(storage + ".history." + scope) || "[]",
      ) as Array<{ question: string; answer: Answer }>;
      const answer = entries.find(
        (e) =>
          e.question === item.question &&
          e.answer.answer.replace(" (percentage)", "") === item.answer,
      )?.answer;
      const ids = scope.startsWith("compare.")
        ? scope.slice(8).split(",")
        : [scope];
      const linked = ids
        .map((id) => docs?.find((d) => d.document_id === id))
        .filter((d): d is Doc => !!d);
      if (!answer?.operands.length || linked.length !== ids.length)
        throw Error();
      setEvidence({ item, docs: linked, selection: { answer, index: 0 } });
    } catch {
      setMessage(
        "Source unavailable. Reopen the original filing and ask the question again.",
      );
    }
  }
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
    if (deleting) return;
    setDeleting(true);
    setMessage("");
    try {
      await remove(d.document_id);
      if (d.document_id === selected) select("");
      dialog.current?.close();
      reload();
    } catch (e) {
      setMessage(explain(e));
    } finally {
      setDeleting(false);
    }
  }

  function removeSaved(id: string) {
    const next = saved.filter((s) => s.id !== id);
    setSaved(next);
    sessionStorage.setItem(SAVED_KEY, JSON.stringify(next));
  }

  return (
    <div className="library">
      {!savedView ? (
        <>
          <div className={docs?.length ? "libraryWithReports" : undefined}>
            <header className="pageHeader">
              <h1>My Reports</h1>
              <p className="sub">
                <span className="wideLabel">
                  Manage annual reports and choose a filing to explore.
                </span>
                <span className="shortLabel">
                  Choose a filing or add a new report.
                </span>
              </p>
            </header>
            <ReportPicker reports={reports} library />
          </div>

          <section className="reports">
            <h2>Your reports</h2>
            {!mock && docs?.some((d) => d.status === "ready") && (
              <Link className="open" href="/research">
                Inspect disclosures and compare reports <FpIcon name="continue" size={14} />
              </Link>
            )}
            {!docs && !error && <p role="status">Loading reports…</p>}
            {docs?.length === 0 && (
              <p className="sub">
                No reports yet. Upload a PDF or open Apple’s 10-K above.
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
                      {d.fiscal_year
                        ? "FY" +
                          String(d.fiscal_year).replace(/^FY/, "") +
                          " · "
                        : ""}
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
                      {s?.error ||
                        (d.status === "failed"
                          ? "Couldn’t read the report. Check for selectable text."
                          : "Reading statements…")}{" "}
                      {d.status === "failed" && (
                        <button
                          className="textLink"
                          onClick={() =>
                            document
                              .querySelector<HTMLInputElement>(
                                ".dropLibrary input",
                              )
                              ?.click()
                          }
                        >
                          Choose another PDF
                        </button>
                      )}
                      {d.status !== "failed" && (
                        <>
                          <progress value={s?.progress} max={100} />{" "}
                          {s?.progress != null ? s.progress + "%" : ""}
                        </>
                      )}
                    </div>
                  )}
                  <button
                    aria-label={
                      (sharedDemo(d.document_id) ? "Remove " : "Delete ") +
                      d.filename
                    }
                    onClick={() => {
                      setMessage("");
                      setRemoving(d);
                      dialog.current?.showModal();
                    }}
                  >
                    <FpIcon name="delete" size={18} />
                  </button>
                </div>
              );
            })}
          </section>
          <dialog
            className="removeDialog"
            ref={dialog}
            aria-labelledby="confirmTitle"
            onCancel={(e) => {
              if (deleting) e.preventDefault();
            }}
          >
            <h2 id="confirmTitle">Remove this report?</h2>
            <p>
              {removing &&
                (sharedDemo(removing.document_id)
                  ? "Remove Apple’s 10-K from this library?"
                  : "Delete " +
                    removing.filename +
                    " and its facts and history?")}
            </p>
            {message && <p role="alert">{message}</p>}
            <div>
              <button
                disabled={deleting}
                onClick={() => dialog.current?.close()}
              >
                Cancel
              </button>
              <button
                disabled={deleting}
                onClick={() => removing && discard(removing)}
              >
                {deleting ? "Removing…" : "Remove"}
              </button>
            </div>
          </dialog>
        </>
      ) : (
        <section id="saved">
          {evidence && (
            <Source
              doc={evidence.docs[0]}
              docs={evidence.docs}
              selection={evidence.selection}
              choose={(selection) => setEvidence({ ...evidence, selection })}
              close={() => setEvidence(undefined)}
            >
              <p>{evidence.item.question}</p>
              <h2>{evidence.item.answer}</h2>
            </Source>
          )}
          {message && <p role="alert">{message}</p>}
          <header className="pageHeader">
            <h1>Saved Answers</h1>
            <p className="sub">
              Revisit answers saved in this browser session.
            </p>
          </header>
          {saved.length === 0 ? (
            <div className="blankState">
              <FpIcon name="bookmark" size={56} />
              <h2>No saved answers yet</h2>
              <p>
                Select the bookmark on an answer to save it with its source.
              </p>
              <Link className="primaryBtn" href="/analyst">
                Ask a question →
              </Link>
            </div>
          ) : (
            <ul className="savedList">
              {saved.map((item) => (
                <li key={item.id} className="savedRow">
                  <div>
                    <strong>{item.question}</strong>
                    <p className="sub">{item.answer ?? item.value}</p>
                    {(item.scope || item.document_id) && (
                      <button
                        className="savedLink"
                        onClick={() => inspect(item)}
                      >
                        View source ↗
                      </button>
                    )}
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
      )}
    </div>
  );
}
