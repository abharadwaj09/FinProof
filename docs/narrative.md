# Annual figures in narrative evidence

This development experiment supplements the frozen FinQA adapter only
after it refuses a question. No production Ask code or historical test
results changed. The runner accepts only the pinned train and dev inputs.
No test predictions were generated.

## What changed

The extractor reads repeated amount-year pairs and parallel lists marked
“respectively” in a retrieved sentence. It separates semicolon clauses,
handles accounting negatives and checks for duplicated normalized
percentages. Each operand carries the metric phrase, raw amount, Decimal
value, scale, unit, year, sentence index and original character offsets.
Sentence indices start at zero in pre-text followed by post-text. Amount
end offsets are exclusive. The year occupies four characters from
year_start. These are text references, not PDF boxes.

The fallback requires two years in the question, one matching series,
at least two thirds of the filtered question concepts, compatible units
and matching source spans. It uses the existing planner, Decimal evaluator
and independent arithmetic recomputation for change, growth, two-year
sums and averages. Growth is a fraction. Original attempts remain
unchanged, including wrong predictions. This design measures the cost of
answering previously refused questions. It cannot fix earlier wrong answers.

## Results and rule changes

All rows count numerical questions. Refusals count as misses.

| Split and version | Correct | Wrong | Refused | Total |
| --- | ---: | ---: | ---: | ---: |
| Train baseline | 888 | 1,019 | 4,220 | 6,127 |
| Train first pass | 1,000 | 1,092 | 4,035 | 6,127 |
| Train after stronger metric and period checks | 995 | 1,049 | 4,083 | 6,127 |
| Train final | 995 | 1,047 | 4,085 | 6,127 |
| Dev baseline | 139 | 156 | 578 | 873 |
| Dev first execution at bd0a712 | 153 | 160 | 560 | 873 |
| Dev after scale check at 661b40e | 153 | 159 | 561 | 873 |
| Dev text only, baseline | 1 | 26 | 171 | 198 |
| Dev text only, final | 15 | 29 | 154 | 198 |

The first training pass sometimes used one generic word to select an
unrelated series or compared adjacent years when the question asked
about two metrics in one year. Stronger checks traded five matches for
43 fewer wrong answers. On development, IPG/2008/page_93.pdf-4 produced
0.0005828 against 582.8. The sentence supplied bare dollar figures and
the question requested millions. The final rule refuses conversion when
the source lacks an explicit scale. This is development tuning. No
independent generalization gain is established.

[All 17 changed development answers](../evaluation/narrative-dev/changes.jsonl)
were previously refused. All came from questions with text-only reference
IDs. All 37 selected amount and year spans matched their source substrings.
That check cannot establish semantic correctness.

### Three additional wrong answers

| ID | Prediction | Reference | Diagnostic |
| --- | ---: | ---: | --- |
| GIS/2019/page_37.pdf-3 | -0.032 | -16 | The wording requests percentage change. The reference subtracts 500 from 484 without division. |
| MSI/2006/page_61.pdf-4 | 232 | 349.5 | The adapter averages 241, 250 and 205. The reference adds 3 to their sum and divides by 2. |
| IP/2012/page_93.pdf-4 | 215.33333 | 324.5 | The adapter averages 231, 205 and 210. The reference adds 3 to their sum and divides by 2. |

All three remain scored wrong. Reference discrepancies need independent
review. No keys were changed. This is a narrow annual-series extractor.
It cannot resolve general prose, missing captions, conflicting metrics,
cross-sentence references or mixed table and text reasoning.

## Reproduce

Use the project virtual environment from the repository root. The output
paths must be new. All predictions precede grading.

```sh
mkdir -p /tmp/finqa-narrative
for split in train dev; do
  curl -fsSL "https://raw.githubusercontent.com/czyssrs/FinQA/main/dataset/$split.json" -o "/tmp/finqa-narrative/$split.json"
  PYTHONPATH=.:backend python evaluation/narrative_run.py /tmp/finqa-narrative "$split" "/tmp/changes-$split.jsonl"
done
diff -u evaluation/narrative-dev/changes.jsonl /tmp/changes-dev.jsonl
```
