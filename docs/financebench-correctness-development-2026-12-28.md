# Financial QA correctness — development diagnostic (2026-12-28)

This is a development-only diagnostic, not a fresh held-out FinanceBench score. The frozen [held-out report](financebench-heldout-2026-12-28.md) is unchanged. The application baseline for the benchmark diagnostic is main at `9ffae4066926abc5a307263c7b6edbef2e48428f`. No held-out answers or evidence were used to tune this change.

## Grader and remaining development coverage

The `strict-units-sign-v2` policy fixes explicit days, years, per-share amounts, percentage points and ratio grading; opposite signs cannot pass numerical tolerance. Regrading the previously sealed nine-question development diagnostic with this policy produces:

| Metric | Count |
| --- | ---: |
| Answered / selected numeric questions | 3/9 |
| Numeric tolerance, regardless of units | 2/9 |
| Strict tolerance with unit and currency | 0/9 |
| Explicit USD question-scale tolerance with unit and currency | 0/9 |
| Supplemental explicit-ratio tolerance (only eligible bare-number golds) | 2/3 |
| Magnitude-only tolerance with unit/currency | 1/9 |
| Sign agreement among magnitude matches | 0/1 |

The two remaining development questions from the already downloaded nine development filings were selected before grading. Both filings ingested; both questions were refused, giving 0/2 coverage and 0/2 strict accuracy, with no execution errors. This is a deliberately selected subset rather than the whole development split; it is not a generalization claim. Predictions were sealed before the new two-question grading. Refusal diagnosis points to question interpretation. One requires a defined fixed-asset turnover computation and another uses a nonstandard metric spelling. Do not guess a metric from the spelling or silently relabel a ratio as a different calculation.

The earlier sign disagreement remains unresolved: magnitude agreement alone is not a correct signed financial answer. Do not flip source signs to match gold without an explicit question convention. The two explicit-ratio unit omissions likewise remain separate from strict scoring. Neither supplemental metric replaces strict accuracy.

## Real filing table + narrative demonstration

This is a hand-authored demonstration on the existing repository's [Microsoft FY2025 Form 10-K](../datasets/reports/microsoft-2025.pdf), **not** a benchmark item. Provider-free deterministic execution (dense retrieval/reranking disabled).

**Question:** What was the change in research and development expenses between FY2024 and FY2025, and what reasons did management provide?

| Evidence | Value | PDF viewer page (one-indexed) |
| --- | ---: | ---: |
| FY2024 research and development expenses | USD 29,510 million | 53 |
| FY2025 research and development expenses | USD 32,488 million | 53 |
| Difference (FY2025 minus FY2024) | USD 2,978 million | Calculated from the two cited cells |
| Management attribution | Cloud and AI engineering and gaming investments, including the Activision Blizzard acquisition | 43 |

Before the fix, the numeric result was correct and the relevant management statement was verified, but a second unrelated future-investment excerpt from a business-description section was also returned. Its legal/regulatory indexing classification bypassed the causal relevance guard. The guard now applies to causal financial questions regardless of evidence type; explicit legal questions keep their own path.

The PDF-backed integration regression asserts the exact Decimal result, both period-specific operands, source-cell bounding boxes and actual PDF text, one relevant verified narrative claim, its separate page and bounding box, and removal of the unrelated claim. Run:

```sh
cd backend
python -m pytest -q tests/test_phase23b_narrative_safety.py
```

This demonstrates one supported table + narrative answer. It does not establish broad narrative accuracy or a general-purpose evidence graph, and the historical FinanceBench narrative refusals remain unresolved. Freeze an explicit candidate revision before collecting fresh evaluation questions and report failures as well as successes.
