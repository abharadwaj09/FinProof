import { connection } from "next/server";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { mock, type BenchmarkRun } from "@/lib/api";
import Lab from "./lab";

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
  rows: (BenchmarkRun["misses"][number] & { correct: boolean })[];
};
function rate(fraction: string) {
  const [hits, total] = fraction.split("/").map(Number);
  if (!total) return "n/a";
  return `${hits} of ${total} (${((hits / total) * 100).toFixed(1)}%)`;
}
async function saved(version: string): Promise<BenchmarkRun[]> {
  const runs: BenchmarkRun[] = [];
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
      runs.push({
        ...meta,
        retrieval: null,
        metrics: {
          "Numerical accuracy": rate(counts.numeric),
          "Overall accuracy": rate(counts.overall),
          "Over-refusal": rate(counts.over_refusal),
        },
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
  const recorded = mock
    ? JSON.parse(
        await readFile(
          join(process.cwd(), "..", "docs", "apple_benchmark.json"),
          "utf8",
        ),
      )
    : null;
  return (
    <Lab v2={await saved("v2")} v1={await saved("v1")} recorded={recorded} />
  );
}
