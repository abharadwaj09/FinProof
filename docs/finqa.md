# FinQA numerical evaluation protocol

The goal is to measure answering from supplied text and tables on unfamiliar
financial questions. This is an offline adapter using FinProof's top-five
retrieval, value parsing, Decimal program interpreter and independent
arithmetic recomputation. It bypasses PDF extraction, the production Ask
planner, typed currency checks and bounding-box verification. Its score
does not measure the live product or certify a verified answer.

## Freeze before scoring

Use the official [FinQA](https://github.com/czyssrs/FinQA) normalized tables,
pre-text, post-text and question. Generate all predictions before reading
reference answers for scoring. Never use reference programs, annotations,
provided retrieval rankings, answer units, question IDs or company names in
prediction. Test input structure, sizes and ticker overlap were inspected
in advance. The development examples informed the adapter. No model was
trained. Training IDs are only used for grouping.

Report correct divided by all numerical exe_ans references, counting refusals
as misses. Also report all questions including yes/no. Compare Decimal
predictions rounded to five places (half even) to the published exe_ans
exactly. No alternative signs, scale factors or percentage interpretations
are tried after seeing the target. This is a local numerical execution
metric, not the official program-equivalence evaluation. Decimal rounding
can differ from binary float at ties.

Report numerical subsets excluding development tickers and local filing
tickers, then also excluding training tickers. Match the first path component
of the dataset ID in uppercase. This does not resolve renamed companies
or affiliated entities. The subsets overlap and are not additive. The
smaller group is too small for broad generalization claims.

## Constraints

The adapter ranks five text sentences or table rows including headers.
It matches labels and fiscal years, supports lookups, differences, sums,
means, ratios and nested relative changes. A prose operand requires a
single year and figure in a clause. It declines tied labels. A standalone
2014 in a numeric table cell is ambiguous because FinQA can encode a dash
that way. The adapter declines that value. R and C denote zero-based table
row and column, T and P denote sentence and clause in joined pre/post text.
Printed numbers use the supplied scale. Explicit percentages become fractions.
Cross-scale inference, conditional reasoning and yes/no remain unsupported.

Development before correcting operation priority produced 126 numerical
matches among 873 numerical questions. The word average inside a metric
such as weighted average shares incorrectly selected a mean when the
question requested a change. Giving change precedence produced 139 of
873 with 156 wrong answers and 578 refusals. Test scoring follows the
freeze commit and uses the corrected development version.

## Reproduce

From the repository root with the virtual environment active, use a fresh
output directory. The runner checks all input digests. The output includes
every question ID, retrieved passages by ID, answer or refusal, expected
answer and outcome. Generated operations include raw operands.

```sh
mkdir -p /tmp/finqa-data
for split in train dev test; do
  curl -fsSL "https://raw.githubusercontent.com/czyssrs/FinQA/main/dataset/$split.json" -o "/tmp/finqa-data/$split.json"
done
PYTHONPATH=.:backend python evaluation/finqa_run.py /tmp/finqa-data test /tmp/finqa-output
```

## First test execution

The predictor and rules were committed in `560cb8c` before test execution.
[Predictions and all misses](../evaluation/finqa-test/questions.jsonl)
are from one run. [Summary](../evaluation/finqa-test/summary.json) and
[diagnostics](../evaluation/finqa-test/analysis.json) use the same predictions.

| Population | Correct | Wrong | Refused | Total |
| --- | ---: | ---: | ---: | ---: |
| All questions | 159 | 197 | 791 | 1,147 |
| Numerical | 159 | 195 | 773 | 1,127 |
| Numerical outside development and local tickers | 6 | 10 | 87 | 103 |
| Numerical also outside training tickers | 0 | 0 | 3 | 3 |

The 103 numerical questions cover 22 ticker IDs. Only DXC remains after
excluding training IDs. Its three questions all concern PDF page 56 in
the same year. IDs ending in -1 and -2 produced incompatible operands.
The one ending in -3 lacked comparison labels. **BLOCKED** Independent
full-filing validation still needs fresh PDFs and separately verified
questions. The adapter should not be used to answer production questions.

### Where performance breaks down

These groups partition the numerical set in three different ways.

| Reference evidence | Correct | Wrong | Refused | Total |
| --- | ---: | ---: | ---: | ---: |
| Table only | 147 | 124 | 421 | 692 |
| Text only | 0 | 42 | 237 | 279 |
| Both | 12 | 29 | 115 | 156 |
| All annotated IDs in top five | 151 | 127 | 510 | 788 |
| At least one ID missing | 8 | 68 | 263 | 339 |
| Single reference operation | 65 | 95 | 475 | 635 |
| Multiple reference operations | 94 | 100 | 298 | 492 |

The independent scoring pass below reads the frozen output and gold
annotations only after prediction. It counts operations by opening
parentheses in the reference program. Reference evidence is a set of IDs,
not a guarantee that the adapter selected or used the right operands.
Eight numerical matches lack at least one annotated source. They count
toward numerical accuracy only.

Of the 788 numerical questions with all annotated evidence retrieved,
637 still missed. The largest refusal groups overall were no matching
label (296) and missing comparison labels (194). Improving retrieval alone
would leave the problem of selecting operands, handling units and planning
operations across clauses. Prioritize these on development data and use
fresh questions for future validation. Do not tune to the published misses.

```sh
PYTHONPATH=.:backend python evaluation/finqa_analysis.py /tmp/finqa-data evaluation/finqa-test/questions.jsonl
```

See the [narrative operand experiment](narrative.md) for subsequent training and development results. The frozen test run above is unchanged.
