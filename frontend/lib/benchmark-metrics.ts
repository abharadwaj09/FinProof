type ScoredRow = {
  category: string;
  expected_value: unknown;
  refused: boolean;
  citation_correct: boolean;
  source_page?: number | null;
  pages?: (number | null)[];
  latency_ms: number;
  error?: string | null;
};

export function benchmarkRate(fraction: string) {
  const [hits, total] = fraction.split("/").map(Number);
  if (!total) return "n/a";
  return `${hits} of ${total} (${((hits / total) * 100).toFixed(1)}%)`;
}

/** Summarize archived rows using the same denominators as the local Bench API. */
export function archivedMetrics(rows: ScoredRow[], calculationCount: string) {
  const answers = rows.filter((r) => !r.refused && !r.error);
  const cited = answers.flatMap((r) =>
    (r.pages ?? []).map((page) => page != null && page === r.source_page),
  );
  const scoredRefusals = rows.filter(
    (r) => r.refused && (r.category !== "trap" || r.expected_value !== null),
  );
  const correctRefusals = scoredRefusals.filter(
    (r) => r.expected_value === null,
  );
  const expectedRefusals = rows.filter(
    (r) => r.category === "clarification" || r.category === "unanswerable",
  );
  const latencies = rows.map((r) => r.latency_ms).sort((a, b) => a - b);
  const median = latencies.length
    ? (latencies[Math.floor((latencies.length - 1) / 2)] +
        latencies[Math.floor(latencies.length / 2)]) /
      2
    : null;
  const rate = (hits: number, total: number) =>
    benchmarkRate(`${hits}/${total}`);
  return {
    "Calculation correctness": benchmarkRate(calculationCount ?? ""),
    "Refusal precision": rate(correctRefusals.length, scoredRefusals.length),
    "Refusal recall": rate(correctRefusals.length, expectedRefusals.length),
    Coverage: rate(answers.length, rows.length),
    "Citation precision": rate(cited.filter(Boolean).length, cited.length),
    "Citation accuracy": rate(
      answers.filter((r) => r.citation_correct).length,
      answers.length,
    ),
    "Median latency": median === null ? "n/a" : `${median.toFixed(2)} ms`,
  };
}
