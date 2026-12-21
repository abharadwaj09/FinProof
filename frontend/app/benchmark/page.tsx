"use client";
import { useState, useEffect } from "react";
import { Play } from "lucide-react";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/evidence";
import { benchmark, explain, mock, type BenchmarkRun } from "@/lib/api";
import "./lab.css";

const systems: Record<string, string> = {
  A: "Plain RAG",
  B: "Table-aware RAG",
  "A-extractive": "Plain extractive",
  "B-extractive": "Table extractive",
  C: "Unverified engine",
  D: "Full FinProof",
};
function Comparison({
  runs,
  group,
  title,
}: {
  runs: BenchmarkRun[];
  group: "metrics" | "categories";
  title: string;
}) {
  return (
    <section>
      <h2>{title}</h2>
      <div className="labScroll" role="region" aria-label={title} tabIndex={0}>
        <table aria-label={title}>
          <thead>
            <tr>
              <th scope="col">
                {group === "metrics" ? "Measure" : "Category"}
              </th>
              {runs.map((r) => (
                <th key={r.system} scope="col">
                  <span>{r.system}</span>
                  {systems[r.system]}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {Object.keys(runs[0][group]).map((k) => (
              <tr key={k}>
                <th scope="row">
                  {k[0].toUpperCase()}
                  {k.slice(1)}
                </th>
                {runs.map((r) => (
                  <td key={r.system} data-testid={r.system + "-" + k}>
                    {r[group][k]}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
export default function Benchmark() {
  const [runs, setRuns] = useState<BenchmarkRun[]>([]);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    benchmark()
      .then((data) => {
        if (active) setRuns(data);
      })
      .catch((e) => {
        if (active) setError(explain(e));
      })
      .finally(() => {
        if (active) setBusy(false);
      });
    return () => {
      active = false;
    };
  }, []);
  async function load(start: boolean) {
    setBusy(true);
    setError("");
    try {
      setRuns(await benchmark(start));
    } catch (e) {
      setError(explain(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="lab">
      {mock && (
        <p role="status" className="mb-5 border-l-4 border-primary pl-3">
          Recorded demo data
        </p>
      )}
      <header className="flex flex-wrap justify-between gap-4 items-center">
        <div>
          <h1 className="font-serif text-4xl md:text-5xl">Benchmark Lab</h1>
          <p>Apple FY2026 · Primary financial statements</p>
        </div>
        {!mock && (
          <Button disabled={busy} onClick={() => load(true)}>
            <Play size={16} />
            Run local demo
          </Button>
        )}
      </header>
      {busy && <p role="status">Loading benchmark results…</p>}
      {error && (
        <div role="alert">
          {error}{" "}
          <button className="underline" onClick={() => load(false)}>
            Reload results
          </button>
        </div>
      )}
      {!busy && !error && !runs.length && (
        <EmptyState
          title="Not yet run"
          description="Run the Apple demo to compare local systems."
        />
      )}
      {runs.length > 0 && (
        <>
          <Comparison runs={runs} group="metrics" title="Latest results" />
          <p className="mt-3">
            The local demo runs extractive retrieval and both FinProof variants.
            Extractive systems select a row from the top chunk.
          </p>
          {["A", "B"]
            .filter((id) => !runs.some((r) => r.system === id))
            .map((id) => (
              <p key={id}>
                {id} · {systems[id]} with an LLM — not yet run. Requires CLI
                credentials.
              </p>
            ))}
          <Comparison
            runs={runs}
            group="categories"
            title="Correct answers by category"
          />
          <section>
            <h2>Misses and run details</h2>
            <p className="mb-3">
              iPhone sales and the CFO are outside the three statements. Both
              questions require refusal.
            </p>
            {runs.map((r) => (
              <details key={r.system}>
                <summary>
                  {r.system} · {systems[r.system]} — {r.misses.length} misses
                </summary>
                <p>
                  {r.timestamp} · {r.parser} · {r.model ?? "No LLM"}{" "}
                  {r.retrieval && "· " + r.retrieval}
                </p>
                <p>
                  Commit {r.git_commit}
                  <br />
                  Key {r.key_hash}
                  <br />
                  PDF {r.pdf_hash}
                </p>
                {r.misses.map((m) => (
                  <article key={m.id}>
                    <strong>{m.question}</strong>
                    <p>Answer · {m.answer}</p>
                    <p>
                      Expected ·{" "}
                      {m.expected_value === null
                        ? m.id === "profit"
                          ? "Ask for clarification"
                          : "Refuse"
                        : `${m.expected_value} ${m.expected_unit}`}
                    </p>
                    <p>
                      {m.reason}. {m.note}
                    </p>
                  </article>
                ))}
              </details>
            ))}
          </section>
        </>
      )}
    </div>
  );
}
