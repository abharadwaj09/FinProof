import { connection } from "next/server";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { mock, type BenchmarkRun } from "@/lib/api";
import {
  archivedMetrics,
  benchmarkRate as rate,
} from "@/lib/benchmark-metrics";
import Lab, { type LabRun } from "./lab";

type SavedRun = Omit<
  BenchmarkRun,
  "retrieval" | "metrics" | "categories" | "misses"
> & {
  counts: {
    overall: string;
    numeric: string;
    over_refusal: string;
    categories: Record<string, string>;
  };
  rows: (BenchmarkRun["misses"][number] & {
    category: string;
    correct: boolean;
    refused: boolean;
    citation_correct: boolean;
    pages?: (number | null)[];
    source_page?: number | null;
    latency_ms: number;
    error?: string | null;
  })[];
};
type Audit = Record<
  string,
  { precision: string; replay_only: Record<string, string | null> }
>;
async function cells(group: string): Promise<Audit> {
  const path = join(
    process.cwd(),
    "..",
    "evaluation",
    "cells",
    group + ".json",
  );
  return JSON.parse(await readFile(path, "utf8"));
}
async function saved(version: string, audit: Audit): Promise<LabRun[]> {
  const runs: LabRun[] = [];
  for (const system of ["C", "D"]) {
    try {
      const path = join(
        process.cwd(),
        "..",
        "evaluation",
        "p7b",
        `${version}-${system}.json`,
      );
      const { counts, rows, ...meta }: SavedRun = JSON.parse(
        await readFile(path, "utf8"),
      );
      const additional = archivedMetrics(rows, counts.categories.calculation);
      runs.push({
        ...meta,
        retrieval: null,
        metrics: {
          "Numerical accuracy": rate(counts.numeric),
          "Overall accuracy": rate(counts.overall),
          "Citation precision": additional["Citation precision"],
          "Cell precision": rate(audit[version + "-" + system].precision),
          "Over-refusal": rate(counts.over_refusal),
        },
        additionalMetrics: additional,
        categories: Object.fromEntries(
          Object.entries(counts.categories).map(([key, value]) => [
            key,
            rate(value),
          ]),
        ),
        misses: rows.filter((row) => !row.correct),
      });
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
    }
  }
  return runs;
}
type SuiteHit = { hits: number; total: number };
type SuiteMetrics = {
  numerical_accuracy?: SuiteHit;
  refusal_accuracy?: SuiteHit;
  overall_success?: SuiteHit;
  incorrectly_verified?: SuiteHit;
  citation_precision?: SuiteHit;
  cell_bbox_accuracy?: SuiteHit;
};
type SuiteSummary = {
  label: string;
  split: string;
  numerical: string;
  refusals: string;
  overall: string;
  badVerified: string;
  citations: string;
  commit: string;
};
function fmtHit(hit?: SuiteHit): string {
  return hit ? `${hit.hits}/${hit.total}` : "—";
}
async function readJsonFile<T>(...parts: string[]): Promise<T> {
  const path = join(process.cwd(), "..", "evaluation", ...parts);
  return JSON.parse(await readFile(path, "utf8")) as T;
}
async function phase22Suites(): Promise<SuiteSummary[]> {
  const specs: {
    label: string;
    split: string;
    file: string[];
    fallbackCommit: string;
    isAdv?: boolean;
  }[] = [
    {
      label: "Phase 22L · Pfizer + ExxonMobil (US GAAP)",
      split: "Fresh frozen, untouched",
      file: ["phase22l", "results_final_phase22l.json"],
      fallbackCommit: "dd069e8",
    },
    {
      label: "Phase 22H vs 22L · Pfizer + ExxonMobil",
      split: "Frozen baseline",
      file: ["phase22l", "results_final_phase22h.json"],
      fallbackCommit: "0ca2e80",
    },
    {
      label: "Phase 22K · Cisco + Mastercard",
      split: "First pass (preserved)",
      file: ["phase22k", "results_final_phase22k.json"],
      fallbackCommit: "d8ebbf7",
    },
    {
      label: "Phase 22K · Cisco + Mastercard",
      split: "Post-tuning (22L)",
      file: ["phase22k", "results_final_post_tuning_phase22l.json"],
      fallbackCommit: "ace865e",
    },
    {
      label: "Phase 22J · J&J + Visa",
      split: "Post-tuning (22L)",
      file: ["phase22j", "results_fresh_phase22l_post_tuning.json"],
      fallbackCommit: "dd069e8",
    },
    {
      label: "Phase 22G · PepsiCo + Intel + Spotify (IFRS)",
      split: "First pass (preserved)",
      file: ["phase22g", "results_deterministic.json"],
      fallbackCommit: "1dd862d",
    },
    {
      label: "Phase 22G · PepsiCo + Intel + Spotify (IFRS)",
      split: "Post-tuning (22L)",
      file: ["phase22g", "results_deterministic_p22l_final.json"],
      fallbackCommit: "dd069e8",
    },
    {
      label: "Phase 22G · Adversarial safety",
      split: "Safety replay (22L)",
      file: ["phase22g", "results_adversarial_p22l_final.json"],
      fallbackCommit: "dd069e8",
      isAdv: true,
    },
    {
      label: "Phase 22C · P&G + Home Depot + Unilever (IFRS)",
      split: "First pass (preserved)",
      file: ["phase22c", "results_config_A.json"],
      fallbackCommit: "9b347a8",
    },
    {
      label: "Phase 22C · P&G + Home Depot + Unilever (IFRS)",
      split: "Post-tuning (22L)",
      file: ["phase22c", "results_config_A_p22l_final.json"],
      fallbackCommit: "dd069e8",
    },
    {
      label: "Phase 22E · NIKE",
      split: "Sanity (preserved)",
      file: ["phase22e_sanity", "results_deterministic.json"],
      fallbackCommit: "d8ebbf7",
    },
  ];
  const out: SuiteSummary[] = [];
  for (const s of specs) {
    try {
      const raw = await readJsonFile<{
        candidate_commit?: string;
        provenance?: { git_commit?: string };
        metrics?: SuiteMetrics;
        total?: number;
        refused_safely?: number;
        critical_failures?: number;
      }>(...s.file);
      const commit = (
        raw.provenance?.git_commit ??
        raw.candidate_commit ??
        s.fallbackCommit
      ).slice(0, 7);
      if (s.isAdv) {
        out.push({
          label: s.label,
          split: s.split,
          numerical: "—",
          refusals: `${raw.refused_safely ?? 0}/${raw.total ?? 0}`,
          overall: `${raw.refused_safely ?? 0}/${raw.total ?? 0}`,
          badVerified: `${raw.critical_failures ?? 0} critical`,
          citations: "—",
          commit,
        });
      } else {
        const m = raw.metrics ?? {};
        out.push({
          label: s.label,
          split: s.split,
          numerical: fmtHit(m.numerical_accuracy),
          refusals: fmtHit(m.refusal_accuracy),
          overall: fmtHit(m.overall_success),
          badVerified: fmtHit(m.incorrectly_verified),
          citations: fmtHit(m.cell_bbox_accuracy ?? m.citation_precision),
          commit,
        });
      }
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
    }
  }
  return out;
}

export default async function Benchmark() {
  await connection();
  const apple = await cells("apple");
  const filings = await cells("filings");
  const suites = await phase22Suites();
  const finqa = await readJsonFile<{
    numerical: { correct: number; total: number };
  }>("finqa-test", "summary.json");
  const recorded = mock
    ? JSON.parse(
        await readFile(
          join(process.cwd(), "..", "docs", "apple_benchmark.json"),
          "utf8",
        ),
      )
    : null;
  return (
    <>
      <Lab
        v2={await saved("v2", apple)}
        v1={await saved("v1", apple)}
        recorded={recorded}
      >
        <section
          className="replay phase22Section"
          aria-labelledby="phase22-heading"
        >
          <h2 id="phase22-heading">
            Multi-filing generalization &amp; safety (Phase 22)
          </h2>
          <div className="phase22Intro">
            All scores below are read directly from saved deterministic
            evaluation JSON files (LLM_PROVIDER=none, zero live API calls).
            First-pass failures are preserved alongside post-tuning replays;
            only the Pfizer + ExxonMobil row is an untouched frozen run on the
            final candidate.
          </div>
          <div className="labScroll" role="region" aria-label="Phase 22 results">
            <table>
              <thead>
                <tr>
                  <th>Suite</th>
                  <th>Protocol</th>
                  <th>Commit</th>
                  <th>Numerical</th>
                  <th>Refusals</th>
                  <th>Overall</th>
                  <th>Incorrectly verified</th>
                  <th>Citations</th>
                </tr>
              </thead>
              <tbody>
                {suites.map((row) => (
                  <tr key={`${row.label}-${row.split}`}>
                    <td>{row.label}</td>
                    <td>{row.split}</td>
                    <td>
                      <code>{row.commit}</code>
                    </td>
                    <td>{row.numerical}</td>
                    <td>{row.refusals}</td>
                    <td>{row.overall}</td>
                    <td>{row.badVerified}</td>
                    <td>{row.citations}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="phase22Intro">
            Separate public benchmark: frozen FinQA test split execution
            accuracy remains{" "}
            <strong>
              {`${finqa.numerical.correct}/${finqa.numerical.total}`}
            </strong>{" "}
            (kept separate from PDF filing evaluations). Zero observed
            incorrectly verified answers on developer-authored sets is not a
            universal guarantee on arbitrary filings.
          </div>
        </section>
        <section className="replay">
          <h2>Archived cell precision</h2>
          <p>
            These archives saved answers without citations. Page comparisons are
            unavailable. Refusals are excluded.
          </p>
          {Object.entries(filings).map(([name, row]) => {
            const extra = Object.values(row.replay_only);
            const score = rate(row.precision);
            const pct = score.match(/([\d.]+)%/)?.[1];
            return (
              <p key={name}>
                <strong>{name.replaceAll("-", " ")}</strong>
                {pct && <progress aria-label={name} value={pct} max={100} />}
                <span>
                  {score === "n/a" ? "No answers" : score}
                  {extra.length > 0 &&
                    " · newly answered on replay " +
                      rate(
                        extra.filter((error) => !error).length +
                          "/" +
                          extra.length,
                      )}
                </span>
              </p>
            );
          })}
        </section>
      </Lab>
    </>
  );
}
