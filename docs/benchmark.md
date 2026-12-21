# Benchmark Lab

Compare answers to 32 questions about Apple's FY2026 primary statements.
The [error ledger](benchmark_errors.md) lists every miss in the recorded
comparison. [Raw runs](../evaluation/results/) preserve the full evidence
and [the Lab snapshot](apple_benchmark.json) contains summary data.

## Reproduce

From a configured checkout, with the backend environment active, run

```sh
source .venv/bin/activate
python -m evaluation.custom_tests.check
python -m evaluation.custom_tests.run
python -m evaluation.custom_tests.report
python -m pytest -q evaluation/custom_tests
(cd backend && pytest)
```

The first command after activation prints the supplied and computed
figures. Every run independently checks the original PDF and verifies
the frozen PDF and key hashes before invoking a system. A discrepancy
stops execution. The checker reads year headings and row labels directly
from PyMuPDF text on printed pages 32, 34 and 36. It recomputes ratios,
changes and two-year CAGR with Decimal. The seven nonnumeric targets
are supplied policy decisions. Matching numbers alone cannot verify them.

The last report command rebuilds the mock snapshot and error ledger from
the newest file per system. The live UI reads the newest available runs
directly via the API. Run metadata uses the worker's UTC clock, Git HEAD
and input hashes. Use a clean checkout for replication. Run durations vary.

## Methods

- A uses page-bounded windows of 500 whitespace tokens with 50 overlap
  and BM25 (k1 1.5, b 0.75). B also attaches fiscal year labels to each
  matching numeric row under a year header. Wrapped or irregular rows
  can escape this heuristic. Retrieval covers the entire filing.
- The CLI-only LLM versions take the top four chunks and share a prompt
  and provider. To run them, configure LLM_PROVIDER (openai or gemini),
  LLM_MODEL and the LLM_API_KEY secret in the process environment, then
  run `python -m evaluation.custom_tests.run --llm`. This transmits questions
  and excerpts of the public Apple filing to that provider. Only these
  evaluation adapters may generate numerical answers. Production code
  does not import them. Provider failures count as misses.
- Optional dense retrieval uses sentence-transformers/all-MiniLM-L6-v2.
  Install `sentence-transformers` separately and add `--embeddings` to
  either CLI mode for reciprocal rank fusion with BM25. The recorded
  runs use BM25 only. The model download probe returned HTTP 403.
- Without the LLM switch, A-extractive and B-extractive pick a row
  in the first retrieved chunk by word overlap. Untagged rows supply
  the first figure. Tagged rows use the requested year. These simple
  variants cannot compute derived figures. They do not represent LLM RAG.
- C uses the same local parser and resolver as D, then directly reads
  operands or evaluates the generated program without the verifier.
  D calls the real /ask route through FastAPI TestClient. Both run on
  a fresh extraction in a temporary database. No parser, verifier or
  taxonomy was tuned. Latency includes question processing and retrieval,
  excluding indexing and extraction. D includes API and trace overhead,
  so the latency gap cannot be attributed solely to verification.

## Scoring

Numerical accuracy filters to rows with a non-null expected value and
counts full question verdicts (`correct`) within that subset. The category
table includes nonnumeric questions too. For C and D the numeric subtotal
is 13/14 lookups, 4/10 calculations and 0/1 numeric trap, or 17/25 (68%).
The correct FY2024 assets refusal counts only in the overall trap category.

The original 18/25 counted a value match on the capex trap even though
the answer omitted the required explanation. All archived runs were
rescored from their saved responses. The original value-only comparison
is preserved as `value_match`. The `numeric_correct` field now requires
the full verdict as well. Answers, question wording, key, run timestamps,
latencies and original runner commits are unchanged.

Answers are normalized using explicit scale and unit conversions.
Statement figures and monetary changes require exact values. Percentages
allow 0.01 percentage points, EPS allows USD 0.01 per share. A numerical
hit on signed capex still fails the trap without an outflow explanation.
A refusal to answer ambiguous profit must also seek clarification to
pass the question. Both extra checks use text patterns.

Refusal recall counts abstentions on the five unanswerables and one
clarification. Precision includes false refusals on numeric questions.
The missing-year refusal trap is scored in its category separately.
Coverage counts non-refused, non-error replies. Citation accuracy checks
the key's printed page and evidence presence among all answers, including
false answers to unanswerable questions. Retrieval quotes must occur in
the cited chunk. This is a page-level check, not a semantic audit of
each operand. The key specifies page 32 even for net income repeated
elsewhere. An empty denominator displays n/a.

The two scope-sensitive refusals are iPhone sales (printed pages 26
and 39) and the CFO (printed page 63). Both are in the full filing,
outside the three primary statements. All systems refused the CFO
question. Both FinProof variants substituted total revenue for iPhone
sales and for Microsoft's revenue. The verifier checked the selected
Apple fact successfully but did not catch the wrong question interpretation.

## Before and after

In the first run (8e13315), numeric header tokens could win the lexical
row match. Commit 4269703 restricted label comparison to alphabetic
terms in both extractive systems. The frozen key was unchanged.
The repeat API run at 86824c1 reproduced the post-change counts.

| System | Correct before | Correct after | Numeric before | Numeric after |
|---|---:|---:|---:|---:|
| A-extractive | 7/32 | 8/32 | 3/25 | 3/25 |
| B-extractive | 7/32 | 8/32 | 3/25 | 3/25 |
| C | 22/32 | 22/32 | 17/25 | 17/25 |
| D | 22/32 | 22/32 | 17/25 | 17/25 |

The extra correct refusal was Microsoft's revenue. This single-filing
development set provides no evidence of generalization. No live LLM
scores are available. The recorded comparison cannot establish an
advantage over LLM RAG or an accuracy improvement from verification.
