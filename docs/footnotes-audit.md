# Financial statement footnotes

FinProof answers from primary statements. The PDF viewer can navigate to
notes. It does not resolve note references automatically or answer from
note-only tables. A citation points to a statement cell, even when its row
names a note. The system does not verify the completeness of the note or
whether a policy in the note qualifies the answer.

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

For a demo, show a cited statement value and then navigate to the note
page manually. Treat note-only disclosures as outside automated coverage.
