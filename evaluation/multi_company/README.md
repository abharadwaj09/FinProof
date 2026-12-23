# Multi-company evaluation

Pre-registered, written by the developer. The test questions and PDF
hashes were committed in `d6c12cf` before the first extraction change
in `c46d7ce`. Their author saw the labels and layouts. The questions
share templates and are not a blind measure of generalization.
The [run report](report.md) separates development, test and stretch.

| Role | Filing | Filename |
| --- | --- | --- |
| Development | Microsoft FY2025 | microsoft-2025.pdf |
| Development | Walmart FY2025 | walmart-2025.pdf |
| Test | JPMorgan Chase FY2024 | jpmorgan-2024.pdf |
| Test | ExxonMobil FY2024 | exxonmobil-2024.pdf |
| Test | Johnson & Johnson FY2024 | jnj-2024.pdf |

## Independent review and freeze

Use Poppler's `pdftotext -bbox` and the rendered PDF to author each test
question. No FinProof code runs in this checker. For each test PDF create
a matching `.jsonl` here, with at least ten distinct questions. Use
`id`, `question`, `expected_status`, `expected_value` and a note explaining
the evidence. Use decimal strings for verified figures.

For numeric rows include `expected_unit`, `operation` (lookup, difference,
margin or growth) and an ordered `sources` array. Use newest then prior
for growth and difference, numerator then denominator for margin. Each
source has the following fields.

- `page` is the one-based PDF page. Coordinates are Poppler points from
  the upper left. Each box is [left, top, right, bottom].
- `cell` bounds exactly one amount. `label_range` gives left and right
  coordinates in that row for `label`. `header` gives top and bottom
  coordinates in that column for the four-digit `year` string.
- `caption_box` bounds the exact `caption`. Use matching source units
  (USD thousands, USD millions, USD billions or USD per share). Ratios
  here use percent rounded to hundredths of a percentage point.

For refusals use `insufficient_evidence`, a null value, a substantive
`note` and a `reason` of `bank_inapplicable`, `wrong_company`, `absent`
or `ambiguous`. Explicitly identify financial measures inapplicable to
the bank in the JPMorgan questions. Review these decisions manually.
The script checks the evidence coordinates, labels, fiscal years,
amounts and arithmetic. It cannot establish whether a refusal is justified
or the question unambiguously asks for the cited figure.

After independent review, run `python evaluation/multi_company/freeze.py --freeze`
from the repository root once. Resolve any mismatches against the source
before running FinProof. Commit the three keys and the new SHA-256 manifest
together before changing the extractor or verifier. Verify with the same
command without `--freeze`. Never overwrite frozen keys.

Run once after implementation. Use the label “pre-registered, written by
the developer”. Report per filing the correct numerical answers, correct
refusals, answerable questions refused, wrong-company answers and all
misses. Report each denominator and explain overlaps. Preserve original
results and disclose any later tuning as loss of held-out status.

## Optional Infosys evaluation

The stretch set uses explicit INR crore captions and a separate
`infosys.sha256`. The independent checker accepts Indian digit grouping
for that unit. Poppler emitted a bell control character in XML on an
unrelated page. The reader replaces XML-invalid control bytes with spaces.

## Reproduction

From the root with backend dependencies and Poppler installed, verify the
frozen set with `python evaluation/multi_company/freeze.py`. The three
recorded runs used the following commands. Output is create-only. Reproduce
in a separate checkout of the commit recorded in each result, before the
corresponding result file was committed.

```sh
PYTHONPATH=backend python evaluation/multi_company/run.py development
PYTHONPATH=backend python evaluation/multi_company/run.py test
PYTHONPATH=backend python evaluation/multi_company/run.py stretch
```

The runner disables LLM settings and uses a temporary SQLite database
and local storage. It uploads each report through the application, then
calls /ask for each question. Only the question and uploaded document ID
are passed to the application. Each numeric response must match the unit
and supplied tolerance after base-unit conversion. A correct refusal
requires insufficient evidence without a result. This scores the decision,
not the quality of the explanation.
