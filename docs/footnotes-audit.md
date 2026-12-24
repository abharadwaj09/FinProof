# Financial statement footnotes

## Source links · limited

Source → Evidence shows the filing's own excerpt. Click the note to open
its PDF page, then choose **Return to cited cell**. Answers still use
primary statements only. A missing link says “No footnote found”.
That can mean the marker was absent from the extracted row label, the
heading was ambiguous, or the note layout was unsupported.

Run `PYTHONPATH=backend python evaluation/footnote_audit.py` from the root.
Each distinct marker on an extracted row counts once across all years.
A link requires a unique numbered heading or a unique local legend.
Counts describe detected references, with no claim about missed markers.

| Filing | Detected | Linked |
| --- | ---: | ---: |
| Apple FY2026 | 0 | 0 |
| Johnson & Johnson FY2024 | 28 | 28 |
| ExxonMobil FY2024 | 24 | 23 |
| Infosys FY2025 | 40 | 40 |

ExxonMobil PDF page 82 has a (1) marker on additions to long-term debt.
The text stream separates the marker from the legend. No link was assigned.
Apple has notes, but no detected row markers in this audit.

### Spot check

I inspected the following ten source rows and destination headings using
`pdftotext -layout` independently of the app. Page numbers start at one.
All ten matched, with zero link errors in this purposive sample. This was
an assistant review of PDF text. It does not establish human sign-off,
precision on uninspected links, excerpt completeness or note-only QA.

| Filing | Row and PDF page | Note | Heading and PDF page |
| --- | --- | --- | --- |
| J&J | Inventories 56 | 3 | Inventories 70 |
| J&J | Long-term debt 56 | 7 | Borrowings 78 |
| J&J | Accrued taxes on income 56 | 8 | Income taxes 79 |
| J&J | Restructuring 57 | 20 | Restructuring 116 |
| ExxonMobil | Sales and other operating revenue 79 | 18 | Disclosures about Segments and Related Information 110 |
| ExxonMobil | Income from equity affiliates 79 | 7 | Equity Company Information 92 |
| ExxonMobil | Long-term debt 81 | 14 | Long-Term Debt 100 |
| Infosys | Property, plant and equipment 275 | 2.2 | Property, plant and equipment 289 |
| Infosys | Cash and cash equivalents 275 | 2.9 | Cash and cash equivalents 299 |
| Infosys | Revenue from operations 277 | 2.18 | Revenue from operations 321 |

## Four source checks

I compared selectable PDF text with Poppler and inspected the label,
period and amount returned by the extractor on the PS05 branch based on
`37c4a31`. Pages here are one-based PDF pages. Amounts are USD millions
except Infosys, which reports INR crore.

| Filing | Statement and note | Finding |
| --- | --- | --- |
| Apple FY2026 | Total net sales, p. 35. Note 2 starts on p. 41 and continues on p. 42. | Both show 478,834. The statement maps to revenue. Note 2 alone breaks out iPhone sales of 254,098 on p. 42, printed p. 39. The Apple benchmark expects a refusal for that question. |
| Johnson & Johnson FY2024 | Inventories (Notes 1 and 3), p. 56. Note 3 on p. 70. | Both show 12,444. Raw materials 2,337, goods in process 2,815 and finished goods 7,292 sum to that amount. On the PS05 base the label cuts off at “Inventories (Not” and the cell maps to FY2023 without a metric. The separate extraction fix at `3c28cbb` recovered the full label, inventory and FY2024 on the same PDF. |
| ExxonMobil FY2024 | Sales and other operating revenue, p. 79. Note 18 starts on p. 110 and includes the breakdown on p. 114. | The statement and note both show 339,247. The extractor preserved the reference 18 in the raw label and kept it out of the value. The note separates 245,143 within ASC 606 and 94,104 outside it. |
| Infosys FY2025 | Consolidated revenue from operations, p. 277. Note 2.18 on pp. 321–322. | The statement shows 162,990 and the note shows 1,62,990. Both denote the same crore amount. The raw label retained 2.18 and the metric mapped to revenue from operations. |

On the PS05 branch the statement locator returned no primary statement
title on any of the four note pages containing the totals, in both
content-stream and sorted text order. This was a targeted inspection of
four cases. It does not establish coverage of all notes or filings.

To inspect the source, run the command below from the repository root.
Replace the page range and PDF with the corresponding row above.

```sh
pdftotext -layout -f 70 -l 70 datasets/reports/jnj-2024.pdf -
```
