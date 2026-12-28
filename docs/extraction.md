# Financial statement extraction

The [Apple review kit](../evaluation/extraction_audit/apple/README.md)
contains the measured results and sample for the bundled filing.
## Apple human review results

A reviewer assessed 50 of 197 facts from one Apple filing, using the
original v2 extraction at commit ee09728 and seed 202602. The
[submitted verdicts](../evaluation/extraction_audit/apple/reviewed.csv)
match every original sample field other than human_verdict.

**Estimated population precision was 98.98% (50 reviewed, 197 total).**
Observed sample precision was 96.00% (48/50). These results describe
this filing before the taxonomy correction. They do not measure recall
or performance on other issuers.

| Original group | Correct / reviewed | Sample precision | Population | Weighted precision |
| --- | ---: | ---: | ---: | ---: |
| Mapped | 40/40 | 100.00% | 186 | 100.00% |
| Unmapped | 8/10 | 80.00% | 11 | 81.82% |
| All | 48/50 | 96.00% | 197 | 98.98% |

The two unmapped balance-sheet observations were both wrong. Eight
of nine unmapped cash-flow observations were sampled and all eight
were correct. Weighting those groups by their population sizes gives
(2 × 0/2 + 9 × 8/8) / 11 for unmapped facts. All three mapped groups
had perfect sample scores, so the overall estimate is (186 + 9) / 197.
The numerator is an estimate, not a count of individually checked facts.

There were two wrong_metric verdicts (2/50). Each other category had
0/50 errors, covering value, period, scale, page and bounding box.

| Sample row | Printed page | Period | Row label | USD millions |
| ---: | ---: | --- | --- | ---: |
| 8 | 34 | FY2026 | Common stock and additional paid-in capital | 104,815 |
| 46 | 34 | FY2025 | Common stock and additional paid-in capital | 93,568 |

### Post-review re-extraction

The [v3 extension](../backend/app/metrics.v3.json) maps the combined
equity balance to common_stock_and_additional_paid_in_capital. Comparing
[the same 50 IDs](../evaluation/extraction_audit/apple/post_fix_comparison.csv)
shows 40/50 mapped before and 42/50 after. Across the full population
186/197 became 188/197 mapped, leaving nine Other facts unmapped.
Only the two reviewed labels and their confidence scores changed.
All six automated checks passed for 197/197 both times.

The reviewer has not assessed the revised labels. Post-fix human
precision is pending. Do not substitute the automated pass rate.
Keep the original facts.csv, audit.csv and summary.json together as
the frozen pre-review export. Its pending status dates from generation.
Reproduce the original score from the repository root with

```sh
python3 evaluation/extraction_audit/score.py evaluation/extraction_audit/apple/reviewed.csv
```

## Run locally

From the repository root, install dependencies with `./scripts/setup.sh`.
Use a local database and the same UPLOAD_DIR as the API. The audit CLI is
an offline operator tool with direct database access. Use it only for
documents you are authorized to review. Keep private exports outside Git.

```sh
source .venv/bin/activate
make seed-demo
cd backend
PYTHONPATH=.:.. python -m evaluation.extraction_audit.export /tmp/apple-review --reindex
cd ..
python evaluation/extraction_audit/score.py /tmp/apple-review/audit.csv
```

Choose a new output directory on each run to protect completed reviews.
Without --reindex the exporter reads stored facts. Use --reindex for
documents indexed before Phase 2B. Add --document-id followed by a ready
document ID to select a different PDF. The default is the seeded filing.
The export writes facts.csv, audit.csv, suspicious.csv, summary.json and
crops/. It generates README.md from that same sample and summary.

## Source and provenance

Processing indexes page text, then enters the extracting stage at 80%.
The transaction that stores the statement grids and facts marks the
document ready. A ready PDF can have zero matching financial statements.
Upload validation is unchanged.

The locator checks the first eight nonempty lines for English statement
titles. It distinguishes comprehensive income from the income statement.
Footer numbers come from a standalone number, a Page label or a trailing
pipe-delimited number in the bottom portion of the page. They stay null
when absent. PDF indexes, rows and columns start at zero.

PyMuPDF page.find_tables() detects ruled grids. When shading omits the
opening row, we extend the grid to the fiscal header. A grid may also clip the
first letters of a row label. Recover a short alphabetic prefix only from a
complete PDF word crossing the left cell boundary, with the rest of the
source label matching exactly. The original grid cell remains intact for
audit; unrelated neighboring text or fuzzy metric guesses are not substituted. Text-based table
detection provides a fallback for unruled pages. Document.statements
stores every detected physical cell including labels and blanks, with
raw text, table ID, row, column and [left, top, right, bottom] in PDF
points from the top left. Merged cells have one physical box.

The widest aligned year band near the top supplies fiscal periods.
A cell uses the nearest year by horizontal center. Full month and day
headers supply end dates. A year alone leaves the date null. Start dates
are unknown. Balance sheet periods are instants. Other periods are
durations. Annual English-language statements with row labels in the
first column are the target. Missing headers, unusual layouts or
non-numeric cells can leave grid entries without facts. Check coverage
against the filing before drawing conclusions.

The first six lines supply the caption. Monetary values use its scale
and default to one if unmarked. Share counts use a separate share unit
when specified. Per-share amounts and percentages have scale one.
Dollar signs on these US statements imply USD. Parentheses indicate
negative values and a standalone dash maps to zero. Each parsed number
uses Decimal and persists as a string alongside the unmodified cell text.

The [v2 taxonomy](../backend/app/metrics.v2.json) checks statement and
section before matching the label alone. Unmapped numeric rows retain
their source labels with a null normalized metric. Cash-flow changes
use separate names from balances. Each fact stores its statement and
section. Activity subheadings inherit operating, investing or financing.
Opening and closing cash and the net change have no activity. Reindex
legacy documents after migrating to populate these fields.

An unqualified Other retains its activity as the distinguishing context.
The combined common stock and paid-in capital row embeds multiple share
quantities. The v3 lookup separates the par-value disclosure from the
combined monetary heading. It never splits the balance into individual
components.

Stable fact IDs use
the document, table, row and column. Rerunning on the same geometry
updates those facts in place. Changed table geometry across parser
versions can leave older coordinates, so use a fresh document for
comparisons. The checked-in export used PyMuPDF 1.28.2.

Before downgrading the migration, export any needed facts. The previous
schema requires both a normalized metric and an end date. Downgrade
removes incompatible derived rows and their edges, and drops the grids.

## Confidence and automated checks

Confidence is a heuristic, not a calibrated probability. Start at 100,
subtract the following penalties and divide by 100.

| Condition | Points deducted |
|---|---:|
| No taxonomy match | 20 |
| Fiscal end date unavailable | 10 |
| Standalone dash | 10 |
| Monetary caption lacks a recognized scale | 10 |

Each exported fact has six automated flags.

- Raw text occurs on the page after whitespace normalization.
- The bounding rectangle has area and lies within the page.
- Parsing the raw text again produces the stored Decimal.
- The sign agrees with accounting parentheses or a leading minus.
- The scale agrees with an independent caption check and unit exceptions.
- No conflicting scaled value shares the metric, period and scope in this document.

Compare within a statement, also including the activity for cash flows.
Use the row label when the normalized metric is null. For example,
operating Other and investing Other remain separate. Two operating
Other rows with unequal scaled values for one year and scope still
trigger a conflict. The original 13 Apple flags involved nine Other
facts across three activities and four vendor receivable facts across
two statements. None remained after reindexing.
The ten highest-priority rows sort by failed check count descending,
then confidence ascending, then dashes first, with source order for ties.
An in-bounds box may still point at the wrong cell. Re-parsing with the
same parser cannot detect all interpretation errors.

## Local Apple reviewer

Download or check out the full p2b-extraction branch. Keep review.html,
apple/audit.csv, apple/crops and the original filing in their repository
locations. No dependency installation, build or API process is required.

Open [review.html](../evaluation/extraction_audit/review.html) in a browser
from the local checkout. Choose the original apple/audit.csv when prompted.
Some browsers restrict file access or storage on local pages. For automatic
loading and more reliable resume, serve static files from the repository root.

```sh
python3 -m http.server 8765 --bind 127.0.0.1
```

Open http://127.0.0.1:8765/evaluation/extraction_audit/review.html and
keep the terminal open. Stop the server with Ctrl+C after export.
Use the same browser profile, address and original CSV to resume. Progress
is stored locally by CSV fingerprint. Clearing site data or ending a private
session can discard progress.

Select a verdict or press 1–7 in the order below to advance. Back and Next
or the arrow keys let you revisit a decision. Next unreviewed finds gaps.
Use Open source page to verify headers, row context and the printed page.
Check for wrong_metric especially when distinguishing a balance from a
cash-flow change. An unmapped row is correct only if no standard metric fits.
Use the more serious error when two apply. The CSV has no notes column.

Once all 50 decisions are recorded, choose Export completed CSV and
save reviewed.csv alongside the original apple/audit.csv. Keep the original
sample unchanged. From the repository root run

```sh
python3 evaluation/extraction_audit/score.py evaluation/extraction_audit/apple/reviewed.csv
```

## Human review

The sample uses Python random.Random with seed 202602. Sort facts by
page, table, row, column and fact ID. Allocate 50 slots (or the full
population if smaller) proportionally by statement using largest
remainders, resolving ties in source order. Randomly reserve 10
unmapped facts without replacement, limited by availability and each
statement's quota. Fill remaining slots randomly within each statement
and shuffle. Check sample_unmapped in summary.json for any shortfall.
The Apple sample includes 10 unmapped facts out of 50 compared with
11 out of 197 overall. The unweighted precision describes the review
sample and should not be advertised as population precision.
The PNGs are 288 dpi clips of the exact boxes. A new upload can have
new IDs even for the same PDF.

Copy audit.csv to reviewed.csv beside facts.csv. Import CSV columns as
text to preserve raw strings and avoid spreadsheet formula evaluation.
Compare each crop with the original PDF, including the row label,
column date, scale caption and page. Use the PDF index plus one for
a one-based viewer. Enter one primary verdict in human_verdict.

- correct
- wrong_value
- wrong_period
- wrong_scale
- wrong_metric
- wrong_page
- wrong_bbox

Leave uncertain entries blank. No human precision is reported until
every verdict is filled in. Run from the repository root.

```sh
python evaluation/extraction_audit/score.py /tmp/apple-review/reviewed.csv
```

Sample precision is the fraction marked correct. For each primary
error type the script reports count, fraction and its complement
(dimension precision). Only one primary error is recorded per row.

### Population estimate

The original Apple population contains 197 facts.
The sample deliberately includes 10 of 11 unmapped facts. This can bias
the plain sample result in either direction. Report weighted_precision
as the population estimate and sample_precision as the sample result.

| Statement | Mapped sample / population | Unmapped sample / population |
| --- | ---: | ---: |
| Income | 15 / 57 | 0 / 0 |
| Balance sheet | 12 / 54 | 2 / 2 |
| Cash flow | 13 / 75 | 8 / 9 |

Within each nonempty statement and mapping group, multiply the reviewed
correct fraction by the population size of the group. Sum those products
and divide by the full population size. The same calculation within mapped
and unmapped groups gives their separate estimates. The scorer uses the
original facts for weights and error details. Each estimate includes the
review count n and population. An unsampled nonempty group prevents an
estimate for the population that contains it. Error counts are observed
sample counts with their own denominator. Small groups can have high
uncertainty even when the overall sample contains 50 reviews.

Coverage counts distinct key metrics present among all facts per fiscal
year in their designated statements. Keep summary.json beside facts.csv
so scoring uses statement header years as well as populated facts.
A year outside a statement's presented years is not_applicable and
excluded from the denominator. A missing metric in a presented year
counts as missing. An entirely undetected statement stays in the
denominator to avoid hiding extraction failures. Coverage measures
presence only.
