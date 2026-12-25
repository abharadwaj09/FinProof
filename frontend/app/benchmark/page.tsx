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
export default async function Benchmark() {
  await connection();
  const apple = await cells("apple");
  const filings = await cells("filings");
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
