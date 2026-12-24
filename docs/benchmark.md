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

## Phase 7B · question matching and over-refusal

The sections above describe the original v1 run. The new comparison
uses the same Apple filing. It tests new questions about that filing,
not performance on new companies or documents.

### Protocol

1. Freeze [37 v2 questions](../evaluation/custom_tests/questions_v2.jsonl)
   and their SHA-256 digest at e11965c, before application changes.
   The checker used the original independent PDF reader and Decimal
   calculations to validate all 24 numerical references before freezing.
   The 13 nonnumeric cases specify refusal or clarification policy.
   The v2 test set was pre-registered (frozen before implementation, but written and seen by the developer).
   This was a single-filing evaluation without blinding.
2. Develop against separate synthetic regression cases. Check company
   and segment qualifiers against the issuer and recognized metric
   phrases. Check original question, selected facts, years, operation
   and operand order before returning evidence, including cache hits.
   The verifier uses the deterministic grammar again, so shared language
   errors remain possible. An unknown qualifier triggers a refusal.
3. Require the immediately preceding fiscal year for a single-year
   growth or change request. State both periods. Preserve signed cash
   outflows and explain their sign on positive-amount requests.
4. Run both rule-parsed systems once on each set at c181c29 after
   implementation. Keep the original keys, scorer, C/D adapters and
   historical results intact. The v2 wrapper also requires an explanation
   for the two positive-outflow traps. No system or scoring changes
   followed inspection of v2 results. Only results and documentation
   were committed afterward.

### Before and after

Over-refusal is the number of refused questions with a numerical target
divided by all questions with a numerical target. The original v1 runs
are [C](../evaluation/results/20261221T161929704494Z-C.json) and
[D](../evaluation/results/20261221T161930263811Z-D.json). There is no
pre-fix run on v2.

| System and set | Overall | Numerical | Over-refusal | Lookup | Calculation | Trap | Clarification | Unanswerable |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| C and D each, v1 before | 22/32 | 17/25 | 7/25 | 13/14 | 4/10 | 1/2 | 1/1 | 3/5 |
| [C, v1 after (tuned-on-v1)](../evaluation/p7b/v1-C.json) | 31/32 | 24/25 | 0/25 | 14/14 | 10/10 | 1/2 | 1/1 | 5/5 |
| [D, v1 after (tuned-on-v1)](../evaluation/p7b/v1-D.json) | 32/32 | 25/25 | 0/25 | 14/14 | 10/10 | 2/2 | 1/1 | 5/5 |
| [C, v2](../evaluation/p7b/v2-C.json) | 33/37 | 20/24 | 2/24 | 8/10 | 10/10 | 2/4 | 2/2 | 11/11 |
| [D, v2](../evaluation/p7b/v2-D.json) | 35/37 | 22/24 | 2/24 | 8/10 | 10/10 | 4/4 | 2/2 | 11/11 |

The tuned-on-v1 results show whether the original fixes worked.
On pre-registered v2, D scored 22/24 (91.7%) on numerical questions
and C scored 20/24 (83.3%).
The largest category drop for D was lookup accuracy, from 14/14
to 8/10. Both systems refused Microsoft revenue and iPhone sales.
D returned insufficient_evidence for each. Both systems correctly
clarified ambiguous profit and retained negative growth on declines.

### All misses in the new runs

| Set and ID | System | Expected | Observed |
|---|---|---|---|
| v1 positive (tuned-on-v1) | C | FY2026 capex −9,041 million with outflow explanation | −9,041,000,000 USD without explanation |
| v2 holdout-07 | C and D | FY2025 inventories 5,718 million | Refused because the guard treated “end” in “fiscal year end” as an unknown qualifier |
| v2 holdout-09 | C and D | FY2025 services revenue 109,158 million | Refused because “revenue came from services” left “services” unmatched |
| v2 holdout-21 | C | FY2025 share repurchases −90,711 million with explanation | −90,711,000,000 USD without explanation |
| v2 holdout-22 | C | FY2025 PP&E payments −12,715 million with explanation | −12,715,000,000 USD without explanation |

D had no misses in the tuned-on-v1 run. Its advantage over C comes from the answer
sentence explaining negative cash flows. C returns raw amounts and
units. This comparison does not isolate a gain from verification.

One additional issue escaped the scoring criteria. Both systems
correctly refused holdout-35, but identified “preceding” as an unknown
qualifier. The real reason is missing FY2023 revenue. Refusal scoring
checks abstention, not the factual quality of the explanation.

Live LLM baselines A and B remain blocked by unavailable provider
credentials. This comparison makes no claim about LLM RAG.

### Inspect saved results

From the repository root with the virtual environment active, run

```sh
python -m evaluation.custom_tests.check_v2
python -c 'from evaluation.custom_tests.compare import report; report()'
```

The second command reads files only. The original one-shot command
was `python -m evaluation.custom_tests.compare` at c181c29. It requires
the output directory to be absent and refuses to overwrite a comparison.
The original Benchmark Lab dataset remains separate.

## Extraction follow-up on the frozen filings

Compared the merged PR #14 tree with `3c28cbb` using the original keys
and scoring code. Each Apple version used a separate local test app to
respect the request limit. Results went to temporary directories. We
matched question IDs within each system and filing, preserving all 185
previously passing pairs. The only gains were J&J questions 1–8.

| Set | Before | After |
| --- | ---: | ---: |
| Apple v1, tuned on v1, C / D | 31/32 and 32/32 | 31/32 and 32/32 |
| Apple v2, pre-registered, C / D | 33/37 and 35/37 | 33/37 and 35/37 |
| Microsoft FY2025, development | 10/10 | 10/10 |
| Walmart FY2025, development | 10/10 | 10/10 |
| JPMorgan Chase FY2024 | 12/12 | 12/12 |
| ExxonMobil FY2024 | 10/10 | 10/10 |
| Johnson & Johnson FY2024 | 2/10 | 10/10 |
| Three US test filings combined | 24/32 | 32/32 |
| Infosys FY2025, separate stretch | 10/10 | 10/10 |

**J&J is no longer held-out.** Its eight original over-refusals informed
the fixes. On PDF page 57 the title wraps before “of earnings” and grid
lines bisect row labels. On page 56 the date caption competed with the
numeric columns. We now match wrapped titles, read whole label words
across grid cells and reject ambiguous year assignments. The original
source cells and their boxes remain available. Across the three US test
filings, numerical answers rose from 16/24 to 24/24, correct refusals
stayed at 8/8 and wrong-company answers stayed at 0/3. These are
regression results on known questions. No new company was evaluated.
