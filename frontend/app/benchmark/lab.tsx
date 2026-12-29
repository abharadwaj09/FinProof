"use client";
import {
  type ReactNode,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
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
export type LabRun = BenchmarkRun & {
  additionalMetrics?: Record<string, string>;
};

const narrowQuery = "(width < 640px)";
function subscribeWidth(onChange: () => void) {
  const media = window.matchMedia(narrowQuery);
  media.addEventListener("change", onChange);
  return () => media.removeEventListener("change", onChange);
}
const narrowSnapshot = () => window.matchMedia(narrowQuery).matches;
const desktopSnapshot = () => false;

function ScrollTable({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  const scroll = useRef<HTMLDivElement>(null);
  const [overflows, setOverflows] = useState(false);
  useEffect(() => {
    const region = scroll.current;
    if (!region) return;
    const measure = () => setOverflows(region.scrollWidth > region.clientWidth);
    const observer = new ResizeObserver(measure);
    observer.observe(region);
    const table = region.querySelector("table");
    if (table) observer.observe(table);
    measure();
    return () => observer.disconnect();
  }, []);
  return (
    <>
      {overflows && <p className="labCue">Scroll for more columns →</p>}
      <div
        className="labScroll"
        role="region"
        aria-label={title}
        tabIndex={overflows ? 0 : undefined}
        ref={scroll}
      >
        {children}
      </div>
    </>
  );
}

const mobileMeasures = [
  ["Numerical accuracy", "Numerical accuracy"],
  ["Calculation correctness", "Calculation correctness"],
  ["Refusal precision", "Refusal precision"],
  ["Refusal recall", "Refusal recall"],
  ["Answer coverage", "Coverage"],
  ["Citation precision", "Citation precision"],
  ["Cell precision", "Cell precision"],
  ["Citation accuracy", "Citation accuracy"],
  ["Median latency", "Median latency"],
] as const;

function AccuracySummary({ runs }: { runs: LabRun[] }) {
  return (
    <section className="accuracySummary">
      <h2>Overall accuracy</h2>
      {[...runs].reverse().map((r) => {
        const score = r.metrics["Overall accuracy"];
        if (!score) return null;
        const pct = score.match(/([\d.]+)%/)?.[1];
        return (
          <div key={r.system}>
            <strong>{systems[r.system] ?? r.system}</strong>
            <span>{score}</span>
            {pct && (
              <progress
                aria-label={systems[r.system] ?? r.system}
                max={100}
                value={pct}
              />
            )}
          </div>
        );
      })}
      {[
        "Numerical accuracy",
        "Citation precision",
        "Cell precision",
        "Over-refusal",
      ].map((metric) => (
        <div key={metric} className="pairedMetric">
          <strong>{metric}</strong>
          <span>
            {[...runs]
              .reverse()
              .map((r) => r.metrics[metric]?.match(/[\d.]+%/)?.[0] ?? "—")
              .join(" / ")}
          </span>
        </div>
      ))}
    </section>
  );
}
function SystemBlocks({ runs }: { runs: LabRun[] }) {
  const ordered: [string, string][] = mobileMeasures.map(([label, key]) => [
    label,
    key,
  ]);
  const extras = [...new Set(runs.flatMap((run) => Object.keys(run.metrics)))];
  const measures = [
    ...ordered,
    ...extras
      .filter(
        (key) =>
          !ordered.some(([label, source]) => label === key || source === key),
      )
      .map((key): [string, string] => [key, key]),
  ];
  return (
    <div className="labBlocks">
      <AccuracySummary runs={runs} />
      {Object.entries(systems).map(([id, label]) => {
        const run = runs.find((r) => r.system === id);
        const status = id.endsWith("-extractive")
          ? run
            ? "Extractive"
            : "Not yet run"
          : run
            ? (run.model ?? "No LLM")
            : id === "A" || id === "B"
              ? "BLOCKED"
              : "Not yet run";
        return (
          <section className="labSystem" key={id}>
            <h3>
              {id.split("-")[0]} · {label} <span>{status}</span>
            </h3>
            {run && (
              <dl>
                {measures.map(([name, key]) => {
                  const value =
                    run.metrics[key] ?? run.additionalMetrics?.[key];
                  return (
                    <div key={key} className="labMetric">
                      <dt>{name}</dt>
                      <dd data-testid={id + "-" + key}>
                        {value ?? "Not reported"}
                      </dd>
                    </div>
                  );
                })}
              </dl>
            )}
          </section>
        );
      })}
    </div>
  );
}

function Comparison({
  runs,
  group,
  title,
}: {
  runs: BenchmarkRun[];
  group: "metrics" | "categories";
  title: string;
}) {
  const narrow = useSyncExternalStore(
    subscribeWidth,
    narrowSnapshot,
    desktopSnapshot,
  );
  if (group === "categories" && runs.length > 1) {
    const sorted = narrow ? [...runs].reverse() : runs;
    return (
      <section className="categoryBars">
        <h2>{title}</h2>
        <p>{sorted.map((r) => systems[r.system]).join("   /   ")}</p>
        {Object.keys(runs[0][group]).map((k) => (
          <div key={k}>
            <strong>{k.charAt(0).toUpperCase() + k.slice(1)}</strong>
            {sorted.map((r) => {
              const v = r[group][k] || "—";
              const pct = v.match(/([\d.]+)%/)?.[1];
              return (
                <span
                  key={r.system}
                  data-testid={r.system + "-" + k}
                  title={systems[r.system] + " · " + v}
                >
                  {pct && (
                    <progress
                      max={100}
                      value={pct}
                      aria-label={systems[r.system] + " " + k}
                    />
                  )}
                  {v.split(" (")[0].replace(" of ", "/")}
                </span>
              );
            })}
          </div>
        ))}
      </section>
    );
  }
  if (narrow)
    return (
      <section>
        <h2>{title}</h2>
        <div className="labBlocks">
          {Object.keys(runs[0][group]).map((k) => (
            <section className="labSystem" key={k}>
              <h3>
                {k[0].toUpperCase()}
                {k.slice(1)}
              </h3>
              <dl>
                {runs.map((r) => (
                  <div className="labMetric" key={r.system}>
                    <dt>
                      {r.system.split("-")[0]} · {systems[r.system]}
                    </dt>
                    <dd data-testid={r.system + "-" + k}>{r[group][k]}</dd>
                  </div>
                ))}
              </dl>
            </section>
          ))}
        </div>
      </section>
    );
  return (
    <section>
      <h2>{title}</h2>
      <ScrollTable title={title}>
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
      </ScrollTable>
    </section>
  );
}
function Systems({ runs }: { runs: LabRun[] }) {
  const narrow = useSyncExternalStore(
    subscribeWidth,
    narrowSnapshot,
    desktopSnapshot,
  );
  if (narrow)
    return (
      <section>
        <h2>System comparison</h2>
        <SystemBlocks runs={runs} />
      </section>
    );
  const measures = Object.keys(runs[0].metrics);
  return (
    <section>
      <h2>System comparison</h2>
      <ScrollTable title="System comparison">
        <table aria-label="System comparison">
          <thead>
            <tr>
              <th scope="col">System</th>
              {measures.map((key) => (
                <th scope="col" key={key}>
                  {key}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {Object.entries(systems).map(([id, label]) => {
              const run = runs.find((r) => r.system === id);
              return (
                <tr key={id}>
                  <th scope="row">
                    {id.split("-")[0]} · {label}
                  </th>
                  {run ? (
                    measures.map((key) => {
                      const value = run.metrics[key];
                      const percent = value?.match(/([\d.]+)%/)?.[1];
                      return (
                        <td key={key} data-testid={id + "-" + key}>
                          {value}
                          {key === "Numerical accuracy" && percent && (
                            <progress aria-hidden value={percent} max={100} />
                          )}
                        </td>
                      );
                    })
                  ) : (
                    <td colSpan={measures.length}>
                      {id === "A" || id === "B" ? "BLOCKED" : "Not yet run"}
                    </td>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
      </ScrollTable>
    </section>
  );
}
export default function Benchmark({
  v2,
  v1,
  recorded,
  children,
}: {
  children: React.ReactNode;
  v2: LabRun[];
  v1: LabRun[];
  recorded: BenchmarkRun[] | null;
}) {
  const [panel, setPanel] = useState("Evaluation results");
  const [engine, setEngine] = useState("C");
  const [version, setVersion] = useState("v2");
  const [original, setRuns] = useState<BenchmarkRun[]>(recorded ?? []);
  const runs = version === "v2" ? v2 : version === "v1" ? v1 : original;
  const activeEngine = runs.find((r) => r.system === engine) ?? runs[0];
  const [loading, setBusy] = useState(!recorded);
  const busy = version === "original" && loading;
  const [error, setError] = useState("");
  useEffect(() => {
    if (recorded) return;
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
  }, [recorded]);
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
          Precomputed results
        </p>
      )}
      <header className="benchmarkHero">
        <div className="benchmarkHeroCopy">
          <p className="benchmarkEyebrow">FINPROOF EVALUATION WORKSPACE</p>
          <h1 className="font-serif text-4xl md:text-5xl">Benchmark Lab</h1>
          <p className="benchmarkSubtitle">
            {panel === "Evaluation results"
              ? "Multi-filing Phase 22 evaluations & archived Apple FY2026 sets"
              : "Apple FY2026 · Primary financial statements (archived)"}
          </p>
          <div className="benchmarkHeroControls">
            <label>
              <span className="wideLabel">Question set </span>
              <span className="shortLabel">Apple FY2026 · </span>
              <select
                aria-label="Question set"
                value={version}
                onChange={(e) => setVersion(e.target.value)}
              >
                <option value="v2">v2 · Pre-registered</option>
                <option value="v1">v1 after · Tuned on v1</option>
                <option value="original">v1 · Local runs</option>
              </select>
            </label>
            {version === "original" && !mock && (
              <Button
                disabled={busy}
                onClick={() => {
                  if (panel === "Evaluation results")
                    setPanel("System comparison");
                  void load(true);
                }}
              >
                <Play size={16} />
                Run benchmark
              </Button>
            )}
          </div>
        </div>
        <div className="benchmarkHeroArtwork" aria-hidden="true">
          <div className="benchmarkFlowCard">
            <div className="benchmarkFlowTop">
              <span className="benchmarkFlowMark">F</span>
              <span>Evidence pipeline</span>
              <span className="benchmarkFlowLive"><i /> READ-ONLY</span>
            </div>
            <div className="benchmarkFlowSteps">
              <div className="benchmarkFlowStep benchmarkFlowSource">
                <span className="benchmarkFlowIcon">PDF</span>
                <span><b>Source filing</b><small>Original pages</small></span>
                <span className="benchmarkFlowTick">✓</span>
              </div>
              <div className="benchmarkFlowConnector"><i /></div>
              <div className="benchmarkFlowStep benchmarkFlowTable">
                <span className="benchmarkFlowIcon">▦</span>
                <span><b>Table evidence</b><small>Cells · periods · units</small></span>
                <span className="benchmarkFlowTick">✓</span>
              </div>
              <div className="benchmarkFlowConnector"><i /></div>
              <div className="benchmarkFlowStep benchmarkFlowMath">
                <span className="benchmarkFlowIcon">∑</span>
                <span><b>Decimal replay</b><small>Independent calculation</small></span>
                <span className="benchmarkFlowTick">✓</span>
              </div>
            </div>
            <div className="benchmarkFlowFooter">
              <span className="benchmarkFlowShield">✓</span>
              <span><b>Evidence-first evaluation</b><small>Results below are read from saved runs</small></span>
              <span className="benchmarkFlowArrow">↗</span>
            </div>
          </div>
          <div className="benchmarkArtworkGlow" />
        </div>
      </header>
      <nav className="benchNav" aria-label="Benchmark views">
        {[
          "Evaluation results",
          "System comparison",
          "By category",
          "Run details",
        ].map((t, i) => (
          <button
            key={t}
            aria-pressed={panel === t}
            onClick={() => setPanel(t)}
          >
            <span className="wideLabel">{t}</span>
            <span className="shortLabel">
              {["Results", "Systems", "Category", "Misses"][i]}
            </span>
          </button>
        ))}
      </nav>
      {panel === "Evaluation results" ? (
        children
      ) : (
        <>
          <p className="setNote">
            {version === "v2"
              ? "This set was pre-registered, frozen before implementation but written and seen by the developer."
              : version === "v1"
                ? "These results were tuned on v1. Use them to check regressions."
                : "Latest local runs. Extractive variants select a row from the top chunk without an LLM."}
          </p>
          {busy && (
            <div role="status" className="skeleton">
              Loading benchmark results…
              <i />
              <i />
              <i />
            </div>
          )}
          {version === "original" && error && (
            <div role="alert">
              {error}{" "}
              <button className="underline" onClick={() => load(false)}>
                Reload results
              </button>
            </div>
          )}
          {!busy && (version !== "original" || !error) && !runs.length && (
            <EmptyState
              title="Not yet run"
              description="Choose another question set or select v1 · Local runs to run the benchmark."
            />
          )}
          {runs.length > 0 && (
            <>
              {panel === "System comparison" && (
                <>
                  <Systems runs={runs} />
                  <p className="mt-3 max-w-prose">
                    Citation precision counts cited pages that match the
                    reference printed page. Each operand counts separately. A
                    page match alone cannot verify the cell or the answer.
                  </p>
                  {version !== "original" && (
                    <p className="mt-3 max-w-prose">
                      Cell precision counts correct numerical answers checked on
                      replay. The archive saved pages and evidence text without
                      boxes. Lookups require a matching PDF cell. Calculations
                      require operand cells verified and result recomputed.
                    </p>
                  )}
                  {["A", "B"].some(
                    (id) => !runs.some((run) => run.system === id),
                  ) && (
                    <p className="mt-3">
                      Blocked baselines require an LLM run from the command
                      line.
                    </p>
                  )}
                  <div className="metadata">
                    {runs.map((r) => (
                      <p key={r.system}>
                        {r.system} · {r.git_commit.slice(0, 7)} ·{" "}
                        {r.timestamp.split("T")[0]} · {r.parser} ·{" "}
                        {r.model ?? "No LLM"}
                      </p>
                    ))}
                  </div>
                </>
              )}
              {panel === "By category" && (
                <Comparison
                  runs={runs}
                  group="categories"
                  title="Correct answers by category"
                />
              )}
              {panel === "Run details" && (
                <section>
                  <div className="runPicker">
                    {runs.map((r) => (
                      <button
                        key={r.system}
                        aria-pressed={r === activeEngine}
                        onClick={() => setEngine(r.system)}
                      >
                        {r.system === "C"
                          ? "Unverified"
                          : r.system === "D"
                            ? "FinProof"
                            : systems[r.system]}{" "}
                        · {r.misses.length}
                      </button>
                    ))}
                  </div>
                  {version !== "v2" && (
                    <p className="mb-3">
                      iPhone sales and the CFO are outside the three statements.
                      Both questions require refusal.
                    </p>
                  )}
                  {runs
                    .filter((r) => r === activeEngine)
                    .map((r) => (
                      <details open className="missDetails" key={r.system}>
                        <summary>
                          {r.system} · {systems[r.system]} — {r.misses.length}{" "}
                          misses
                        </summary>
                        <p>
                          {r.timestamp} · {r.parser} · {r.model ?? "No LLM"}{" "}
                          {r.retrieval && "· " + r.retrieval}
                        </p>

                        {r.misses.map((m) => (
                          <article key={m.id}>
                            <strong>{m.question}</strong>
                            <span className="missReason">{m.reason}</span>
                            <p>
                              Expected ·{" "}
                              {m.expected_value === null
                                ? m.id === "profit" ||
                                  ("category" in m &&
                                    m.category === "clarification")
                                  ? "Ask for clarification"
                                  : "Refuse"
                                : `${m.expected_value} ${m.expected_unit}`}
                            </p>
                            <details>
                              <summary>Answer and notes</summary>
                              <p>{m.answer}</p>
                              <p>{m.note}</p>
                            </details>
                          </article>
                        ))}
                        <details>
                          <summary>Run metadata</summary>
                          <p>
                            Commit {r.git_commit}
                            <br />
                            Key {r.key_hash}
                            <br />
                            PDF {r.pdf_hash}
                          </p>
                        </details>
                      </details>
                    ))}
                </section>
              )}
            </>
          )}
        </>
      )}
    </div>
  );
}
