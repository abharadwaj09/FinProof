# Multi-company evaluation

Status **BLOCKED** pending the source PDFs. No answer keys or results have
been produced. Use the full text-based US Form 10-K for each fiscal year.
Keep files under `datasets/reports/`.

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

After the US reports, treat the FY2024–25 integrated annual report
(`infosys-2025.pdf`) as separate work. The US checker does not establish
support for rupees or crore-based amounts.
