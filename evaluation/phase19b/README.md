# Phase 19B Pre-Registered Developer-Authored Frozen Evaluation

## Reproducible Filing Acquisition

Download the three official FY2024 public filings into `evaluation/phase19b/candidates/` (or set `FINPROOF_CANDIDATES_DIR` to the directory containing them) and verify SHA-256 hashes before running `evaluation/phase19b/run_eval.py`:

| Filing | Company | Official Source URL | Expected SHA-256 |
|---|---|---|---|
| `coca-cola-2024-ars.pdf` | The Coca-Cola Company | `https://investors.coca-colacompany.com/filings-reports/all-sec-filings/content/0001104659-25-024268/0001104659-25-024268.pdf` | `c314314bc8f73a1b674dc3681b9ff073d9be305d40163f8378e19e8d9ca33ef0` |
| `caterpillar-2024-10k.pdf` | Caterpillar Inc. | `https://d18rn0p25nwr6d.cloudfront.net/CIK-0000018230/d10913c3-95ae-450c-9432-f55a05fa18c0.pdf` | `110055e522c516a7965a3042a4de175be05a17f919a110680771f4cd5bcafd47` |
| `novartis-2024-20f.pdf` | Novartis AG | `https://www.novartis.com/sites/novartis_com/files/novartis-20-f-2024.pdf` | `75e819827f8bbe0dac80939db6d783cd8b9279912d336f1409d3b31104d40632` |

## Scoring & Methodology Notes

- `results_initial.json`: Pre-fix baseline run (`0/29` numerical, `5/5` refusals, `0/34` incorrectly verified).
- `results.json`: Post-fix run after adding statement-title, thin-space, and metric-alias fixes (`13/29` numerical, `5/5` refusals, `0/34` incorrectly verified, `31/31` page citation precision, `29/31` cell/bbox replay accuracy).
- Unanswered numerical questions count as numerical failures; `0` incorrectly verified answers in this frozen set is an empirical result on 34 questions, not a universal zero-hallucination guarantee.
- Live Gemini invocation is not inferred from latency alone; `baseline_comparison.json` records actual Gemini `usageMetadata` token counts and response status on the 12-question matching subset (`FinProof 10/12` vs `Gemini RAG 4/12`).
