# Filing assumptions before generalisation

Baseline `f7c7b03`. Line references below refer to this revision. No fixed
Apple page index, company name or fiscal year appeared in extraction,
the scope guard or verification. Several rules depend on the sample's
layout and terminology. This audit is a work list, not an accuracy study.

| Location | Finding | Required handling |
| --- | --- | --- |
| backend/app/documents.py 113–121, extraction.py 185 | The browser omits the optional company. Extraction falls back to the first statement line, which can be a title. Form is absent. | Identify issuer and form from labelled cover evidence. Treat conflicts and missing identifiers explicitly. |
| extraction.py 13–44 | Three English title patterns, exact lines within the first eight, restricted prefixes and a lower-page numeric footer. | Confirm titles with period and financial row evidence. Keep printed page unknown if unclear. |
| extraction.py 47–83 | Years must be isolated near the top and dates use full English month names. The widest band wins. | Derive columns from supported header layouts and reject ambiguous dates and alignments. |
| extraction.py 86–116, 121–181 | First grid, alternating shading, first-column labels, colon sections, three cash activities, nearest year by cell centre. Captions use six lines. | Validate headers per table, section and column. Avoid guessing from nearby notes. |
| extraction.py 182–211, metrics.py 39–69 | A dollar sign anywhere implies USD. Western digit grouping, dashes as zero, EPS and shares by alias, first scale for money and second for shares, fallback to one. Scope comes from the caption. | Require supported currency, scale and scope evidence for each row. Preserve signs, dashes and unknowns. |
| metrics.v2.json 2–79, metrics.v3.json 1–7, metrics.py 7–36 | Product/service net sales, vendor non-trade receivables, term debt, shares used for EPS, restricted cash, equity awards, buybacks and combined stock/APIC with par-value details reflect sample wording. | Retain valid aliases. Add alternatives only with evidence. Keep unknown lines unmapped. |
| extraction.py 217–250 | Ready can mean a text index with no statement facts. | Distinguish absent statements, unreadable tables and unsupported scans in Library and Ask. |
| question_parser/rules.py 10–82, scope.py 10–183 | Annual years, English words, US currency terms, product/service phrases, limited legal suffixes and ASCII names. | Compare explicit entity and segment against this filing. Refuse unknown qualifiers or currencies. |
| ask.py 128–130, resolution.py 39–74, verification/question.py 10–55 | Issuer may come from the same unreliable rows being checked. Net income defaults to income statement. | Bind evidence to a cover-identified issuer, period and unique statement. Test wrong-company requests. |
| verification/checks.py 43–98, 118–166 | Six-line caption, English scale after “in”, special share handling, three-letter currency syntax, missing scale accepted. CAGR needs annual dates. Scope compares stored labels. | Independently validate currency and scale against PDF evidence. Preserve separate recomputation. |
| ask.py 156–165, statements.py 60–70 | Thousand/million/billion labels and verified USD chart conversion only. | State supported units. Hide inapplicable charts. |
| frontend/app/analyst/page.tsx 17–25, 225–241, 261–280, components/rail.tsx 38–46, app/library/page.tsx 92–100 | Implicit demo selection, filename inference, fixed questions, heading and footer. | Require explicit sample selection. Derive questions from filing facts. |
| frontend/app/statements/page.tsx 143, components/statements/figures.tsx 110–113, charts.tsx 68–85, 168–280 | Fixed USD millions, share thousands, five balance groups and revenue/margin assumptions. | Use filing-specific units and show only supported charts. |

The checksum-pinned sample, recorded mock responses and Apple-only Benchmark
Lab are intentional. Keep the Apple keys and result files unchanged.

## Evaluation order

Use Microsoft and Walmart for development. Before changing extraction or
verification, use an independent PDF reader to check each of at least ten
questions per test company. Record page, label, year, units, operands,
expected result and tolerance. Check refusal rationale too. For JPMorgan,
mark bank-inapplicable metrics explicitly. Freeze the three sets and PDF
checksums in a separate commit. Do not run FinProof on these filings until
implementation is complete. Run once. Label results “pre-registered,
written by the developer”. Report answers, correct refusals, over-refusals,
wrong-company answers and every miss per filing. Disclose any subsequent
changes with before/after counts and loss of held-out status. Evaluate
Infosys separately after the US reports.
