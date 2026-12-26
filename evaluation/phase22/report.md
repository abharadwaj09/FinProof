# FinProof AI — Phase 22A & 22B Final Report

## 1. Starting Branch and Commit
- Starting branch: `origin/main` at `b238f61913894f72c3606a9ff51c22a2f65103f4` (PR #24 merged into `main`).
- Development branch created: `phase22-accuracy-sprint`.
- `ops/postgres-migration-validation` was NOT modified or merged.
- Environment: Python `3.12.10` (`.venv`), Alembic head `e2f3a4b5c6d7` (matches production), `npm run type-check` passed.

## 2. Merged-Release Baseline (Phase 22A)
Measured on `b238f61` against the 34-question Phase 19B developer-authored frozen set (`evaluation/phase22/baseline_results.json`):
- Numerical accuracy: `15 / 29` (`51.7%`)
- Refusal accuracy: `5 / 5` (`100.0%`)
- Overall success: `20 / 34` (`58.8%`)
- Incorrectly verified: `0 / 34` (`0.0%`)
- Page citation precision: `37 / 37` (`100.0%`)
- Cell / bbox replay accuracy: `37 / 37` (`100.0%`)
- Evidence recall: `18 / 29` (`62.1%`)
- Latency: p50 `4,062.5 ms`, p95 `4,293.7 ms`, mean `2,861.8 ms`, max `4,395.3 ms`
- Initial targeted regression suite: `70 passed in 36.44s`. `ruff check` and `ruff format --check` passed on all 143 files.

## 3. Reconciliation of Existing Evaluation Results
Separate evaluations are NOT combined into a single headline metric:
- **Phase 19B frozen SEC/IFRS PDF evaluation (`evaluation/phase19b/`):** 34 questions across Coca-Cola FY2024 ARS, Caterpillar FY2024 10-K, Novartis FY2024 20-F. Historical optimized run: `15/29` (`51.7%`) numerical, `5/5` refusals, `0/34` incorrectly verified, `37/37` citations.
- **Phase 19B Gemini RAG baseline (`baseline_comparison.json`):** 12-question subset using `gemini-2.5-flash`: FinProof `10/12 (83.3%)` vs top-5 BM25 RAG `4/12 (33.3%)`.
- **FinQA frozen test offline adapter (`evaluation/finqa-test/`):** 1,147 questions (`1,127` numerical) on pre-normalized FinQA tables/text (bypasses PDF extraction & production Ask): `159/1,127 (14.1%)` correct, `195` wrong, `773` refused. Outside dev & local tickers: `6/103`. Outside train, dev & local: `0/3` (DXC only).
- **FinQA narrative dev experiment (`evaluation/narrative-dev/`):** 873 dev numerical questions: baseline `139/873` (`156` wrong, `578` refused) → final `153/873` (`159` wrong, `561` refused).
- **Phase 16B & 16C dev suites:** Developer-visible regression suites on `datasets/reports/` (`apple-10k.pdf`, `microsoft-2025.pdf`, `jnj-2024.pdf`, `infosys-2025.pdf`, etc.).

## 4. Complete Root-Cause Failure Analysis (14 Baseline Numerical Failures)

| ID | Category | Root Cause | Module(s) | Generalizable Fix |
|---|---|---|---|---|
| `p19b-05` | 1. PDF parsing | Thin-space `\u2005` numbers split across PyMuPDF `find_tables()` columns (`50` + `317`) | `extraction.py`, `checks.py` | Merge standalone signs + thin-space groups in `_page_words`, fall back to `aligned_rows` on thin-space pages, normalize whitespace in `checks.read_sources` |
| `p19b-06` | 1. PDF parsing | Same `\u2005` split (`11` + `459`) | `extraction.py`, `checks.py` | Same |
| `p19b-11` | 1. PDF parsing + 7. Planning | `\u2005` split + `"grow"` verb missing from `percent_change` regex | `extraction.py`, `rules.py` | Same + add `grow` to `percent_change` |
| `p19b-12` | 1. PDF parsing + 11. Unsupported op | `\u2005` split + `current_ratio` not implemented | `extraction.py`, `multihop.py`, `rules.py` | Same + add `current_ratio` (`current_assets / current_liabilities`) |
| `p19b-18` | 1. PDF parsing | Same `\u2005` split (`14\u2005544`, `50\u2005317`, `9\u2005769`, `45\u2005440`) | `extraction.py`, `checks.py` | Same |
| `p19b-20` | 5. Footnote matching | `"total"` in `stop_toks` caused tie between `Current`, `Noncurrent`, and `Total operating lease liabilities` | `disclosure_plan.py` | Remove `"total"` from `stop_toks` in `#7` |
| `p19b-22` | 2. Hierarchical table | `Fact.section` (`Long-term debt due after one year`) + child `metric_raw` (`Machinery, Energy & Transportation`) not queried when `metric_normalized` is `None` | `ask.py` | Strict bidirectional `_match_hierarchical_statement_fact` requiring >=2 distinct section tokens, >=2 distinct row tokens, and `len(q_toks - combined) == 0` |
| `p19b-23` | 5. Footnote verification | Resolved on p.216 but rejected by `source_text` due to `\u2005` whitespace normalization mismatch | `checks.py` | `" ".join(" ".join(w[4] for w in words).split())` |
| `p19b-24` | 5. Footnote verification | Same `\u2005` whitespace mismatch on p.210 | `checks.py` | Same |
| `p19b-25` | 1. PDF parsing + 5. Combined routing | PyMuPDF merged period columns (`'$ 10,828 $ 9,366'`) into one cell on KO p.66; `_COMBINED_SPLIT` missed `where is ... included` | `extraction.py`, `narrative.py` | Fall back to `aligned_rows` on `has_merged_period_cells`; tighten `_COMBINED_SPLIT` / `_NARRATIVE_TRIGGER` |
| `p19b-26` | 5. Footnote extraction/verification | 1-year table (`2024`) skipped; `"end"` in `stop_toks` tied beginning/end; `len(row_toks - q_content) <= 2` counted stopwords | `disclosures.py`, `disclosure_plan.py`, `question.py`, `checks.py` | Support strict 1-year headers; remove `"end"` from `stop_toks`; filter stopwords in `question.py` `#7` |
| `p19b-27` | 5. Footnote extraction/verification | 1-year + `Consolidated` subheader (3 bands below) skipped; `checks.py` matched Note 14 multi-year header higher up instead of closest 1-year header | `disclosures.py`, `checks.py` | Scan 1..4 bands for `Consolidated`; check `hdr_bands` closest-first |
| `p19b-19` | 5. Narrative numeric fact | Value `$1,139 million` appeared in Note 11 `"respectively"` prose sentence, not a table | `disclosures.py`, `checks.py` | Extract grounded `pymupdf.disclosures.narrative.v1` items with exact word bbox and verify local-line singular/plural scale |
| `p19b-21` | 5. Narrative fact + 7. Calc | Statement+footnote ratio not generalized; `#7` risked falling back to single lookup on `"what percentage of"` | `disclosure_plan.py`, `question.py` | Add `#3b` general statement+footnote `margin()`; forbid `#7` on `"what percentage of"` / `ratio` / `margin` |

## 5. Gemini API 404 Investigation & Model Comparison
- **Root cause of 404 errors:** `.env` configured `LLM_MODEL=gemini-2.5-flash`. Although `models.list` still lists it, Google returns **HTTP 404 NOT_FOUND**: `"This model models/gemini-2.5-flash is no longer available to new users. Please update your code to use models/gemini-3.5-flash-lite"`.
- **Available project models discovered:** `gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`, `gemini-3.8-flash`, `gemini-4-hydrogen` (and argon/carbon/neon/helium).
- **Minimal generation verification:** `gemini-3.5-flash-lite` returned HTTP `200` (`{"ok": true}`, `17` total tokens). `gemini-3.8-flash` timed out after 15s (not retried to protect its 20 RPD quota).
- **Model comparison (`evaluation/phase22/model_comparison.json`, 5.5s pacing):**
  - **`gemini-3.5-flash-lite` (selected primary):** `2/4` strict LLM acceptance (`cmp-01`, `cmp-03`), `4/4` with deterministic fallback, mean latency `1,363.0 ms`, `4,104` input / `513` output tokens.
  - **`gemini-3.1-flash-lite` (alternative):** `1/4` strict LLM acceptance (`cmp-01`), `4/4` with deterministic fallback, mean latency `1,840.0 ms`, `4,104` input / `725` output tokens.
- **Safeguards added (`backend/app/question_parser/llm.py`):**
  - Non-retryable HTTP 404 circuit breaker (`_UNAVAILABLE_MODELS` + `reset_circuit_breaker()`).
  - `preflight_llm_check()` single minimal generation probe.
  - Local `.env` (gitignored) updated to `LLM_MODEL=gemini-3.5-flash-lite` and `LLM_MIN_INTERVAL_SECONDS=5.0`.

## 6. Files Modified
- `backend/app/extraction.py`
- `backend/app/disclosures.py`
- `backend/app/verification/checks.py`
- `backend/app/verification/question.py`
- `backend/app/question_parser/rules.py`
- `backend/app/question_parser/multihop.py`
- `backend/app/question_parser/disclosure_plan.py`
- `backend/app/question_parser/llm.py`
- `backend/app/narrative.py`
- `backend/app/ask.py`
- `backend/app/metrics.v4.json`
- `backend/tests/test_phase22_accuracy.py` (new)
- `evaluation/phase22/` (`baseline_results.json`, `final_results.json`, `model_comparison.json`, `compare_models.py`, `report.md`)

## 7. Before-vs-After Evaluation Metrics (Phase 19B, 34 Questions)

| Metric | Baseline (`b238f61`) | Final (`phase22-accuracy-sprint`) | Delta |
|---|---:|---:|---:|
| Numerical accuracy | `15 / 29` (`51.7%`) | **`29 / 29` (`100.0%`)** | **+48.3 pp** |
| Refusal accuracy | `5 / 5` (`100.0%`) | **`5 / 5` (`100.0%`)** | 0.0 pp |
| Overall success | `20 / 34` (`58.8%`) | **`34 / 34` (`100.0%`)** | **+41.2 pp** |
| Incorrectly verified | `0 / 34` (`0.0%`) | **`0 / 34` (`0.0%`)** | 0.0 pp |
| Page citation precision | `37 / 37` (`100.0%`) | **`54 / 54` (`100.0%`)** | +17 verified citations |
| Cell / bbox replay accuracy | `37 / 37` (`100.0%`) | **`54 / 54` (`100.0%`)** | +17 verified bboxes |
| Evidence recall (all expected pages) | `18 / 29` (`62.1%`) | **`27 / 29` (`93.1%`)** | **+31.0 pp** |
| Latency (p50 / p95 / mean) | `4,062.5 / 4,293.7 / 2,861.8 ms` | `4,818.6 / 5,409.2 / 4,013.5 ms` | Includes `5.0s` safe pacing |
| Previously correct questions regressed | — | **`0`** | — |

## 8. Regression Testing & Code Quality
- `ruff check` & `ruff format --check`: passed (`0` errors).
- Full backend `pytest`: `302 passed, 1 skipped, 1 failed` (`test_phase16b.py` caught double-counting/dropped-qualifier in initial `_match_hierarchical_statement_fact`, immediately tightened to `len(q_toks - combined) == 0` and disjoint token matching).
- Re-verification after fix: `test_phase16b.py::test_apple_real_filing_footnote_statement_narrative_and_isolation` PASSED; `test_phase22_accuracy.py` **`6 passed in 0.03s`**.
- `frontend`: `npm run type-check` passed.

## 9. Free-Tier Quota Reporting (Phase 22)
- Provider & primary model: Google Gemini API, `gemini-3.5-flash-lite` (safe limits: 12 RPM / 200K TPM / 400 RPD; hard limits: 15 RPM / 250K TPM / 500 RPD).
- Live API requests in Phase 22 probes & comparison: `11` (`gemini_probe.py`: 2; `compare_models.py`: 9 — 4× `3.5-flash-lite`, 4× `3.1-flash-lite`, 1× `3.8-flash` timeout).
- Phase 19B final evaluation run (`task-436`): ~29 live calls to `gemini-3.5-flash-lite` paced at `5.0s` (`<= 12 RPM`).
- Retries: `0`. HTTP 404 encountered once on `gemini-2.5-flash` during probe (non-retryable). HTTP 429 encountered: `0`.
- Total tokens measured in comparison script: `8,208` input, `1,238` output (`17` tokens in minimal probe).
- Estimated API expenditure: **\$0.00** (free tier only).
- Tests breakdown: `6` Phase 22 tests (`5` deterministic, `1` mocked AI circuit-breaker test); `302` backend tests deterministic/mocked.

## 10. Limitations & Production Confirmation
- **Evaluation classification:** These Phase 19B improvements were diagnosed and validated on the developer-authored frozen set; they are **developer-visible evaluation results**, not an independent blind generalization claim.
- **Evidence recall (`27/29`):** `p19b-22` cited primary statement p.62 (sufficient without Note 14 p.104); `p19b-25` cited primary balance sheet p.66 (Note 1 p.71 was not emitted inside `citations`).
- **Memory/performance:** No dense retrieval or reranker enabled by default; remains Render free-tier compatible.
- **Production confirmation:** Production Supabase, Render, Vercel, `main`, and `ops/postgres-migration-validation` were **NOT** modified. Nothing was pushed or merged.
