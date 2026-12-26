# FinProof AI — Phase 22I: Pretrained ML Document Understanding & Adaptive Evidence Extraction

## 1. Experiment Isolation & Exact State

- **Experiment branch:** `phase22i-document-intelligence` (isolated git worktree `D:\FinProof\FinProof-phase22i`)
- **Base commit (untouched stable candidate):** `0ca2e80ecf2880eb96f913fb03f39620b80c0884` (`phase22-accuracy-sprint`, PR #25)
- **Production state:** Untouched (`b238f61`, Alembic revision `e2f3a4b5c6d7`, no new database migrations)
- **Isolated ML venv:** `D:\FinProof\.venv-docling` (Python 3.12, completely separate from `FinProof\.venv`)
- **API usage:** `0` live AI API calls (`LLM_PROVIDER=none`, outbound HTTP guard enabled), `$0.00` expenditure

## 2. Installed Parser & Pretrained Model Versions

- **Docling:** `docling==2.159.2`, `docling-ibm-models==4.0.6`, `docling-parse==7.29.1`
- **PyTorch (CPU-only):** `torch==2.16.0+cpu`, `torchvision==0.29.2+cpu`
- **Pretrained weights (HuggingFace cache, zero training/fine-tuning):**
  - `models--docling-project--docling-layout-heron`: **163.8 MB**
  - `models--docling-project--docling-models` (TableFormer ACCURATE): **341.6 MB**
- **Measurement tooling:** `psutil==7.2.2` polling actual RSS of the process + all recursive child processes every 20–50 ms (not `tracemalloc` alone)
- **Disk footprint:** `1,611.3 MB` isolated venv + `505.4 MB` pretrained weights = **~2.12 GB total**
- **Hardware:** Windows, `7.69 GB` RAM, `12` logical CPUs, no NVIDIA GPU (CPU inference)

## 3. Existing PyMuPDF vs. Pretrained Docling (12-Page Benchmark)

Evaluated on identical single-page PDF slices preserving original mediabox coordinates across 7 filings (`spotify_20f.pdf`, `intel_10k.pdf`, `pepsico_10k.pdf`, `pg_10k.pdf`, `unilever-2024.pdf`, `coca-cola-2024-ars.pdf`, `caterpillar-2024-10k.pdf`). Artifacts: `evaluation/phase22i/results_pymupdf_baseline.json` and `evaluation/phase22i/results_docling_vs_pymupdf.json`.

| Metric | PyMuPDF (`0ca2e80`) | Docling `2.159.2` (TableFormer ACCURATE, CPU) |
|---|---:|---:|
| Statement heading match | **11 / 11 (100%)** | **11 / 11 (100%)** |
| Ground-truth anchor recall | **49 / 49 (100%)** | **49 / 49 (100%)** |
| Valid bounding boxes | **936 / 936 (100%)** | **1,495 / 1,495 (100%)** |
| Total time (12 pages) | **1.20 s** | **479.82 s** (~8 min) |
| Warm mean latency / page | **0.10 s / page** | **24.81 s / page** (**248x slower**) |
| Cold-start + first page | < 0.2 s | **208.09 s** |
| Baseline import RSS | — | **317.7 MB** (before model load) |
| **True peak RSS (incl. children)** | **91.02 MB** | **928.42 MB** (**10.2x higher**) |
| Total disk footprint | app venv only | **~2.12 GB** (`1,611.3 MB` venv + `505.4 MB` weights) |
| Render free-tier (512 MB RAM) | **Compatible** | **OOMs (NO-GO)** |

### Key Qualitative Finding (`pg_note10_debt`, P&G Note 10 p. 62)
- Docling's layout model naturally merged P&G's two-line heading (`"NOTE 10 SHORT-TERM AND LONG-TERM DEBT"`), detected **2 tables** and **76 numeric cells** (vs. PyMuPDF's 1 table / **18 numeric cells** on the short-term commercial paper schedule), and tagged `0–9` `row_section` rows per table across the 12 pages.
- However, Docling did **not** solve accounting semantics, reporting currency disambiguation (its benchmark text check still saw `"EUR note"` tranches in P&G's USD schedule), or footnote/caption linkage (`footnote_caption_items=0`, `merged_header_cells=0` across all 12 pages).
- On all 11 primary statements, PyMuPDF matched Docling `11/11` on headings and `49/49` on anchors at **248x faster speed** and **1/10th the RSS**.

## 4. Lightweight Extraction Diagnostics & Adaptive Evidence Retrieval

Implemented in `phase22i-document-intelligence` with **zero ML dependencies**:

1. **`backend/app/diagnostics.py`**:
   - `diagnose_extraction(facts, disclosures, pages)` reports missing statements, unrecognized statement pages, facts missing period/currency/scale, ambiguous table rows, and unresolved note-table labels without modifying verification decisions.
   - `adaptive_retrieve_candidates(items, query, ...)` reuses `app.retrieval.retrieve_disclosures()` (BM25 + metadata filters), applies accounting semantic guards (`gross_vs_net`, `adjusted_vs_reported`, `segment_vs_consolidated`, `cash_capex_vs_noncash_asset`), and classifies misses into `candidate_found`, `semantically_incompatible`, `extraction_gap`, or `absent_from_source`.
2. **`backend/app/disclosures.py`**:
   - Joined split multi-line note headings (`NOTE N\nTITLE`) and extended `_NOTE_WORD_HEADING` to accept uppercase headings without mandatory punctuation.
   - Generalized `_detect_scale_currency()` to prefer explicit reporting-currency symbols/declarations over incidental debt-instrument labels (e.g., `"1.13% EUR note due November 2023"` in a USD filing).
3. **`backend/tests/test_phase22i_diagnostics.py`**:
   - `5 passed in 0.37s`; `ruff check` passed cleanly.

## 5. Comparative Evaluation (Config A vs. Config B)

| Suite / Metric | Config A: Stable Phase 22H (`0ca2e80`) | Config B: + Multi-line Note Heading, Currency Fix & Diagnostics |
|---|---:|---:|
| Phase 22C numerical accuracy | 21 / 22 | 21 / 22 |
| Phase 22C refusal accuracy | 6 / 6 | 6 / 6 |
| Phase 22C overall success | 27 / 28 | 27 / 28 |
| Phase 22C incorrectly verified | 0 / 28 | 0 / 28 |
| Phase 22C citation / bbox | 42 / 42 | **43 / 43** |
| **Phase 22C evidence recall** | 21 / 22 (95.5%) | **22 / 22 (100.0%)** |
| Phase 22G post-tuning overall | 22 / 22 | **22 / 22** |
| Phase 22G adversarial safety | 17 / 17 (0 critical) | **17 / 17 (0 critical)** |

### Why `p22c-19` Remains Conservatively Refused
- With the multi-line heading fix, FinProof now **retrieves the exact P&G Note 10 commercial paper cell (`3,327` on page 63)** (`evidence_recall` `21/22` → `22/22`).
- With `_detect_scale_currency()` fixed, the operand is now extracted correctly as **`USD 1,000,000`** (previously misclassified as `EUR`).
- Independent verification in `checks.py` (`valid_unit()`) **still conservatively refuses** `p22c-19` because page 62 omits `"in millions"` locally and within the prior 6-page note window. Per policy, we did **not** relax `valid_unit()` thresholds (`0/28` incorrectly verified).

Config C (live Docling integrated into the pipeline) was **not** integrated into production/backend because measured RSS (`928.42 MB`) exceeds Render's 512 MB free tier and CPU latency (`24.81 s/page`) makes full-filing ingestion impractical (~83 minutes for a 200-page report).

## 6. PR #25 CI Findings (`0ca2e80`)

- **Passed:** `Vercel`, `Vercel Preview Comments`, `backend-and-eval` (both), `check` (both), `frontend` (both), `windows-compatibility` (both).
- **Failed:**
  - `checks`: exceeded 25-minute GitHub Actions timeout (`25m14s` / `25m15s`).
  - `e2e`: failed 32 Playwright specs due to **outdated UI copy selectors** after commits `594d660` and `53d91b7` on `main` (not Phase 22H regressions). Confirmed directly in source:
    - `frontend/e2e/neutral.spec.ts:5` expects heading `"Ask any annual report anything."`, but `frontend/components/report-picker.tsx` now renders `"Make sense of annual reports."`.
    - Multiple specs expect `"Open Apple’s 10-K"` / `"Upload an annual report"` link on the Welcome page, whereas `report-picker.tsx` now puts `"Open Apple’s 10-K"` inside the `library` branch only.
    - `frontend/e2e/benchmark.spec.ts:37` expects `"A-extractive"` / `"B-extractive"`, while `frontend/app/benchmark/lab.tsx` now renders `"Plain extractive"` / `"Table extractive"`.

## 7. API Usage, Production Feasibility & Decisions

- **API usage & expenditure:** `0` live AI API calls (`LLM_PROVIDER=none`), `$0.00` spent.
- **ML integration decision (Docling in production):** **NO-GO** for Render free-tier production (`928.42 MB` RSS, `~2.12 GB` disk, `24.81 s/page` CPU). Viable only as an optional local research extractor for complex multi-table footnote pages (such as `pg_note10_debt`).
- **Recommended release candidate:** Keep **`0ca2e80`** (`phase22-accuracy-sprint`, PR #25) as the stable release candidate, optionally cherry-picking the lightweight zero-ML fixes from `phase22i-document-intelligence` (`diagnostics.py` + `disclosures.py` multi-line note heading & explicit currency-declaration fixes) after review.
