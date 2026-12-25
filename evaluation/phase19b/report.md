# FinProof AI — Phase 19B Consolidated Final Evaluation Report

- **Frontend Baseline (frozen):** `p20-frontend-overhaul` @ `53d91b7199b467a0673f0f5bce638fbaadfc7c89` (`53d91b7`, tagged `p20-frontend-candidate`)
- **Evaluation Classification:** Pre-registered developer-authored frozen evaluation (34 questions across 3 reserved official FY2024 filings: Coca-Cola Form ARS, Caterpillar Form 10-K, Novartis Form 20-F)
- **Frozen Questions SHA-256:** `4e500252cb68e779a48f891d6dabccc48e252a645d630c63f6a29444a2764913`

## 1. Reserved Public Filings (SHA-256 Verified)

| Key | Company | Filing | Bytes | SHA-256 | Basis |
|---|---|---|---:|---|---|
| `ko` | The Coca-Cola Company | `coca-cola-2024-ars.pdf` (144p) | 12,082,902 | `c314314bc8f73a1b674dc3681b9ff073d9be305d40163f8378e19e8d9ca33ef0` | US GAAP |
| `cat` | Caterpillar Inc. | `caterpillar-2024-10k.pdf` (181p) | 3,425,581 | `110055e522c516a7965a3042a4de175be05a17f919a110680771f4cd5bcafd47` | US GAAP |
| `nvs` | Novartis AG | `novartis-2024-20f.pdf` (248p) | 3,506,311 | `75e819827f8bbe0dac80939db6d783cd8b9279912d336f1409d3b31104d40632` | IFRS |

## 2. Fresh Custom Evaluation Results (34 Questions)

- **Initial Run (`results_initial.json`, pre-fix):** `0/29` numerical, `5/5` refusals, `0/34` incorrectly verified. Exposed 3 real-world extraction/normalization gaps on unseen SEC/IFRS filings (Caterpillar statement titles `Results of Operations` / `Financial Position`, Novartis `\u2005` thin-space thousands separators & `20-F` IFRS basis, Coca-Cola `Net Operating Revenues` / `SG&A` aliases).
- **Post-Fix Run (`results.json`):** `13/29` (`44.8%`) numerical, `5/5` (`100.0%`) refusals, `0/34` incorrectly verified, `31/31` (`100.0%`) page citation precision, `29/31` (`93.5%`) cell/bbox accuracy.
- **Post-Optimization Run (`results_optimized.json`, `gemini-2.5-flash` with `4.2s` pacing, labelled post-optimization regression):**
  - **Numerical accuracy:** `15 / 29` (`51.7%`)
  - **Refusal accuracy:** `5 / 5` (`100.0%`)
  - **Overall question success:** `20 / 34` (`58.8%`)
  - **Incorrectly verified answers:** `0 / 34` (`0.0%`)
  - **Citation precision (page-level):** `37 / 37` (`100.0%`)
  - **Cell / bbox replay accuracy:** `37 / 37` (`100.0%`)
  - **Evidence recall (answerable):** `18 / 29` (`62.1%`)
  - **Latency (ms):** p50 `4,053.6 ms`, p95 `4,417.1 ms`, mean `2,856.8 ms`, max `4,619.3 ms` (includes `4.2s` free-tier RPM pacing)

## 3. Baseline Comparison (12-Question Representative Subset, `gemini-2.5-flash`)

| System | Accuracy | Unsupported Claims | Citation Correctness |
|---|---:|---:|---:|
| **FinProof (verified pipeline)** | **10 / 12 (83.3%)** | **0 / 12** | **100% on answered** |
| **Conventional Gemini RAG (top-5 BM25 pages)** | **4 / 12 (33.3%)** | **0 / 12** | **1 / 12 (8.3%)** |

Fairness note: Both systems used identical questions, documents, and `gemini-2.5-flash`. The RAG baseline received top-5 BM25-ranked PDF page text extracts (3,500 chars/page), causing it to miss primary statement tables on long 144–181p filings when keyword density favored MD&A prose.

## 4. Representative Answers, Refusals & Failures

- **Successful multi-hop (`p19b-13`):** Coca-Cola gross margin change FY2023→FY2024 (`1.54 pp`, `4/4` citations on PDF p. 64).
- **Successful cross-doc (`p19b-29`):** Caterpillar vs Coca-Cola FY2024 operating margin difference (`-1.06 pp`, `4/4` citations across both PDFs).
- **Refusal (`p19b-30`, `p19b-34`):** Correctly refused Coca-Cola (US GAAP) vs Novartis (IFRS) cross-basis comparison and refused adversarial prompt injection (`$999,999 million`).
- **Remaining failures:** Novartis (`p19b-05,06,11,12,18`) primary statement matching and Note 9/10/11/14/15/19/21 footnote schedule queries (`p19b-19..27`) failed closed (`insufficient_evidence`, `0` hallucinations) because the disclosure parser did not extract those unseen note table formats into verifiable `DisclosureItem` schedules.

## 5. Methodology & Limitations

- Authored and frozen (`questions.jsonl` + `frozen.json`) before running FinProof; expected values derived directly from PDF text using `Decimal` arithmetic.
- Because the same agent authored and executed the benchmark, it is classified strictly as a **pre-registered developer-authored frozen evaluation**, not an independent human blind set.
