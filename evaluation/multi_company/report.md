# Multi-company filing evaluation

**Pre-registered, written by the developer.** The three test filings scored
24 of 32 overall, 16 of 24 numerical and 8 of 8 expected refusals. All
eight misses were over-refusals on Johnson & Johnson. There were zero
wrong-company answers on three explicit cross-company prompts.

The keys and sources were visible during development. Several taxonomy
aliases reflect labels in these filings. The repeated question templates
and small sample limit what these scores establish. They do not estimate
accuracy on unseen companies, measure full-table extraction or compare
FinProof with LLM RAG.

## Independent inspection

One-based PDF pages, checked with Poppler using pdfinfo, pdftotext layout
and bounding boxes, and pdfimages. All six PDFs opened through the final
page and contained extractable consolidated statements with annual
columns and amounts. No financial statement checked here required OCR.

| Filing | Pages | Balance sheet | Income | Text exceptions |
| --- | ---: | ---: | ---: | --- |
| Microsoft FY2025 | 107 | 55 | 53 | 2, 44 and 76 have no text or embedded images |
| Walmart FY2025 | 102 | 55 | 53 | None without text |
| JPMorgan Chase FY2024 | 436 | 176 | 174 | None without text |
| ExxonMobil FY2024 | 159 | 81 | 79 | None without text |
| Johnson & Johnson FY2024 | 140 | 56 | 57 | Image-only covers on 1 and 140 |
| Infosys FY2025 | 370 | 275–276 | 277–278 | Text present throughout, including illustrated pages |

This is a structural check. Completeness against an original publisher
copy and the absence of individual scanned elements are unconfirmed.
Scanned reports are unsupported.

## US filings

| Split | Filing | Overall | Correct numbers | Correct refusals | Over-refusals | Wrong-company answers on entity probes |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Development | Microsoft | 10/10 | 8/8 | 2/2 | 0/8 | 0/1 |
| Development | Walmart | 10/10 | 8/8 | 2/2 | 0/8 | 0/1 |
| Test | JPMorgan Chase | 12/12 | 8/8 | 4/4 | 0/8 | 0/1 |
| Test | ExxonMobil | 10/10 | 8/8 | 2/2 | 0/8 | 0/1 |
| Test | Johnson & Johnson | 2/10 | 0/8 | 2/2 | 8/8 | 0/1 |

The development results were also 10/10 each on an earlier development
pass. The final development and single test runs used commit `dca62d2`.
There were no subsequent model, parser, extraction or verification
changes. Each filing had six lookups, one growth question, one change
question, a Tesla request and a year beyond the filing. JPMorgan also
correctly refused gross profit and cost of goods sold. Its bank income
statement on PDF page 174 presents interest and noninterest lines without
those measures. Neither refusal implies a zero amount.

Numerical scoring uses exact amounts and 0.01 percentage point tolerance
on growth. Correct refusals are counted separately. Over-refusals are
included in numerical misses. See [method](README.md), [frozen manifest](frozen.json),
[development records](development-results.jsonl) and [test records](test-results.jsonl).

## Every miss

All are from Johnson & Johnson. Amounts are USD millions except growth.

| Question ID suffix | Expected line | Expected | PDF page | Response |
| --- | --- | ---: | ---: | --- |
| 1 | FY2024 net earnings | 14,066 | 57 | No matching net income |
| 2 | FY2024 sales to customers | 88,821 | 57 | No matching revenue |
| 3 | FY2024 gross profit | 61,350 | 57 | No matching gross profit |
| 4 | FY2024 research and development expense | 17,232 | 57 | No matching research and development |
| 5 | FY2023 total assets | 167,558 | 56 | Several facts matched |
| 6 | FY2024 total liabilities | 108,614 | 56 | No matching total liabilities |
| 7 | FY2024 sales growth | 4.30% | 57 | No matching FY2024 revenue |
| 8 | FY2024 change in total assets | 12,546 | 56 | No matching FY2024 total assets |

The independent source cells exist. The responses establish seven missing
matches and one ambiguity. The precise extraction or resolution cause is
unconfirmed. No second test run was performed.

## Optional Infosys stretch

The [separate run](stretch-results.jsonl) on `b2e7bb9` scored 10/10,
with 8/8 numerical, 2/2 correct refusals, 0/8 over-refusals and 0/1
wrong-company answers. There were no misses. The checker used [its own
manifest](infosys.sha256). Results cover selected consolidated INR crore
figures only. Standalone accounts, continuation pages without explicit
units, lakh amounts and currency conversion are outside this evaluation.
The later general title and repeated-header change was not re-evaluated
on Infosys.
