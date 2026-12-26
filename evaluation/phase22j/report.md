# FinProof AI — Phase 22J: Adaptive Document Understanding & Financial Semantic Intelligence

## 1. Experiment Branch, Commit & Scope

- **Experiment branch / worktree:** `phase22j-adaptive-semantics` (`D:\FinProof\FinProof-phase22j`)
- **Base commit:** `a5c74deea0b296ecbb1011e61402f109329bde14` (`phase22i-document-intelligence`)
- **Protected stable release candidate:** `0ca2e80ecf2880eb96f913fb03f39620b80c0884` (`phase22-accuracy-sprint`, PR #25 — **untouched**)
- **Production state:** Untouched (`b238f61`, Alembic revision `e2f3a4b5c6d7`, zero new database migrations)
- **API usage & expenditure:** `0` live AI API calls (`LLM_PROVIDER=none`, outbound HTTP guard enabled), `$0.00` spent

## 2. Phase 22I Integration Audit (Part 1)

At commit `a5c74de`, `adaptive_retrieve_candidates()` and `diagnose_extraction()` in `backend/app/diagnostics.py` were **isolated helpers** not imported by `ask.py` or `disclosure_plan.py`. Valid but unfamiliar statement rows (stored in `Fact` with `metric_normalized=None`) and disclosure rows (stored in `DisclosureItem` with `metric_key=None`) already persisted in SQLite/PostgreSQL with full provenance (raw label, numerical cell text, bounding box, period, currency, scale, statement, section, scope), **but `RuleParser` refused them prematurely as `"No matching metric found"` before searching raw labels**.

## 3. Unified Raw-Evidence Recovery & Real `/ask` Integration (Parts 2 & 3)

No database migration was needed: `Fact` (`metric_normalized` nullable) and `DisclosureItem` (`metric_key` nullable) already act as the unified raw-evidence store.

- **`backend/app/diagnostics.py`**:
  - Added `recover_unclassified_fact(rows, query, company, embedding_provider=None)` to search raw `Fact` rows when canonical `RuleParser` mapping misses. Applies strict lexical coverage (`>= 2` tokens or exact phrase substring + `>= 0.65` coverage), optional `FastEmbedProvider` (`BAAI/bge-small-en-v1.5`) fallback when `ENABLE_DENSE_RETRIEVAL=true`, mandatory accounting semantic guards (`gross_vs_net`, `adjusted_vs_reported`, `segment_vs_consolidated`, `cash_capex_vs_noncash_asset`), note-scoped/non-lookup exclusion, and ambiguity rejection on conflicting ties.
  - Added `classify_refusal_reason(query, rows, disclosures, pages)` distinguishing `extraction_gap`, `semantically_incompatible`, `missing_metadata`, and `absent_from_source`.
- **`backend/app/ask.py`**:
  - Wired `recover_unclassified_fact()` and `classify_refusal_reason()` directly into `/ask` **after** `_match_hierarchical_statement_fact()` returns `None`, scoping `"cannot match"` / `"Which "` / `"Only fiscal years"` guards solely around `recover_unclassified_fact()` so hierarchical segment lookups (e.g., Caterpillar `p19b-22`) remain intact.
  - Recovered raw facts are **never auto-verified**: they flow through the exact same `lookup()` independent PDF verifier (source text, bbox, period, currency, scale, scope).
  - Fixed `sentence()` empty-`parsed.metrics` crash by falling back to `data["operands"][0]["metric_raw"]`.
- **P&G Note 10 scale provenance (`backend/app/verification/checks.py`)**:
  - Updated `_pdf_disclosure_caption()` to include the page's own printed bottom-margin unit footer (`page_lines[-5:]` when explicitly declaring a scale — P&G p. 62 prints `"Amounts in millions of dollars except per share amounts or as otherwise specified."` at `y0=703.0`).
  - Aligned `_D_NOTE_WORD` and `_pdf_note_markers_on_page()` with `disclosures.py` multi-line `"NOTE N\nTITLE"` heading joining.
  - No verification threshold was relaxed.

## 4. Semantic Model & Lightweight Classifier Ablation (Parts 4 & 5)

Evaluated on `evaluation/phase22j/benchmark_semantic.py` (54 training / 32 unseen test examples including 13 hard negative accounting traps across gross vs net, adjusted vs reported, segment vs consolidated, cash capex vs noncash asset additions, cash generated from operations vs net operating cash flow, and trade vs broader receivables). Artifact: `evaluation/phase22j/results_semantic_ablation.json`.

- **Model:** Existing `FastEmbedProvider` (`BAAI/bge-small-en-v1.5` ONNX, `load_s=3.97s`, `368.9 ms` total inference for 32 items, standalone peak RSS `239.07 MB`).

| Method | Precision | Recall | F1 | Positives (`19`) | Hard-Neg Abstention (`13`) | Hard-Neg FPs |
|---|---:|---:|---:|---:|---:|---:|
| `lexical_only` | 0.581 | 0.947 | 0.720 | 18/19 | 1/13 | 12 |
| `dense_semantic_only` (`bge-small`) | 0.548 | 0.895 | 0.680 | 17/19 | 1/13 | 12 |
| **`lexical_plus_guards`** | **0.783** | **0.947** | **0.857** | **18/19** | **9/13** | 4 |
| `combined_lexical_dense_guarded` | 0.773 | 0.895 | 0.829 | 17/19 | **10/13** | 3 |
| `logreg_classifier_guarded` (54 ex, `numpy`) | **1.000** | 0.211 | 0.348 | 4/19 | **13/13** | **0** |

**Findings:**
- Dense semantic similarity alone produces **12/13 false positives on accounting hard negatives**, empirically confirming it must never establish accounting equivalence on its own.
- Accounting semantic guards jump F1 from `0.720 → 0.857` (lexical) and `0.680 → 0.829` (combined), eliminating 67–75% of hard-negative false positives.
- The 54-example pure-`numpy` logistic-regression classifier achieves `1.000` precision (`0` FPs) but only `0.211` recall (`4/19`), so per policy it is **not** integrated.

## 5. End-to-End Regression & Ablation Results (Part 7)

| Suite | Phase 22H (`0ca2e80`) | Phase 22I (`a5c74de`) | **Phase 22J (Integrated)** |
|---|---:|---:|---:|
| Phase 19B (overall / num / cites / bad) | 34/34, 29/29, 54/54, 0 | — | **34/34, 29/29, 54/54, 0** |
| Phase 22C (overall / num / recall / bad) | 27/28, 21/22, 21/22, 0 | 27/28, 21/22, 22/22, 0 | **28/28, 22/22, 22/22, 0** (`p22c-19` verified!) |
| Phase 22E NIKE sanity (overall / num / bad) | 10/10, 7/7, 0 | — | **10/10, 7/7, 0** |
| Phase 22G post-tuning (overall / num / bad) | 22/22, 18/18, 0 | 22/22, 18/18, 0 | **22/22, 18/18, 0** |
| Phase 22G adversarial safety | 17/17 (0 critical) | 17/17 (0 critical) | **17/17 (0 critical)** |
| Full backend `pytest` | 313 passed, 1 skipped | — | **321 passed, 1 skipped** (`612.38s`, pre-2-line scope fix; Phase 19B/22G re-verified post-fix) |

## 6. Fresh Frozen Blind Generalization Challenge (Part 8)

Two brand-new official 2026 SEC EDGAR `ARS` PDFs never seen in any earlier phase (`evaluation/phase22j/frozen_challenge.json`, SHA-256 `E66A31C4...`; `questions.jsonl`, SHA-256 `F61EDEA6...`):
- **Johnson & Johnson** (`jnj_ars.pdf`, 144p, `sha256: 4e1c3edb...`)
- **Visa Inc.** (`visa_ars.pdf`, 138p, `sha256: 99ce1190...`)

Zero tuning was performed on J&J or Visa. The only fix between the crashed first attempt and the completed Phase 22J run was the generalizable empty-`parsed.metrics` guard in `sentence()` (`ask.py:449`).

| Metric | Phase 22H (`0ca2e80`) | **Phase 22J (Adaptive Recovery)** | Delta |
|---|---:|---:|---:|
| **Numerical accuracy** | 7 / 15 (46.7%) | **13 / 15 (86.7%)** | **+40.0 pp** |
| **Unfamiliar raw-label accuracy** | **0 / 5 (0.0%)** | **4 / 5 (80.0%)** | **+80.0 pp** |
| Refusal accuracy | 3 / 3 (100.0%) | **3 / 3 (100.0%)** | `0` regressions |
| Overall success | 10 / 18 (55.6%) | **16 / 18 (88.9%)** | **+33.3 pp** |
| Incorrectly verified* | 1 / 18 | 1 / 18 | `p22j-09` narrative route |
| Mean query latency | 431.2 ms | **145.1 ms** | Faster |

\*`p22j-09` (`"What was Visa litigation provision in FY2026?"`) triggered `narrative_only` routing on the word `"litigation"` and returned a verified Note 20 legal excerpt (`actual_value=null`) instead of the numeric `$1,764M` line item; zero hallucinated numbers occurred. `p22j-12` (`"What was Visa operating margin in FY2026?"`) remained an abstention because the multi-hop ratio planner only consumes canonical `operating_income` facts.

**Six blindly recovered verified answers (zero new aliases added):**
`p22j-05` (Visa FY2026 Operating income `$28,110M`), `p22j-06` (Visa FY2026 OCF `$23,728M`), `p22j-07` (J&J FY2025 Restructuring `$228M`), `p22j-08` (Visa FY2026 Network and processing `$1,066M`), `p22j-10` (Visa FY2026 Professional fees `$1,014M`), `p22j-11` (J&J FY2025 Accrued rebates, returns and promotions `$19,124M`).

## 7. Realistic Full-Stack Memory & Production Compatibility (Part 11)

Measured via `evaluation/phase22j/measure_app_rss.py` (`psutil` polling FastAPI + SQLite + 138-page `visa_ars.pdf` ingestion + `/ask`, artifact `evaluation/phase22j/results_app_rss.json`):
- **Default sparse mode (`ENABLE_DENSE_RETRIEVAL=false`):** **`179.06 MB` peak RSS** (`47.66s` total incl. ingest) — fits comfortably in Render's 512 MB free tier (~333 MB headroom).
- **Optional dense mode (`ENABLE_DENSE_RETRIEVAL=true`):** `179.56 MB` peak RSS when lexical recovery succeeds without loading ONNX; standalone `BAAI/bge-small-en-v1.5` peak RSS is **`239.07 MB`**, so worst-case combined ingestion + ONNX loading stays near Render's 512 MB ceiling. Keep `ENABLE_DENSE_RETRIEVAL=false` in production.

## 8. Playwright & CI Findings (Part 10)

- **`quality.yml` 25-minute timeout** is caused directly by the 32 failing Playwright tests each waiting up to 90s for outdated UI selectors (`32 × 90s ≈ 48 min` inside one 25-minute job).
- Fixed initial navigation (`page.goto("/analyst")` → `page.goto("/")`) in `frontend/e2e/multihop.spec.ts`, `frontend/e2e/phase16b.spec.ts`, and `frontend/e2e/phase16c.spec.ts` (preserving 100% of behavioral assertions).
- Remaining selector updates documented (not yet run in live Chromium in this worktree): `neutral.spec.ts` (`"Ask any annual report anything."` → `"Make sense of annual reports."`, `"Choose file"` → `"Upload annual report"`), `filing.spec.ts` (button vs link on `/`), and `benchmark.spec.ts` (`lab.tsx` only renders `<details open>` for the active engine tab).

## 9. Recommended Release Architecture & Candidate

- **Release architecture:** Keep Render production on `LLM_PROVIDER=none`, `ENABLE_DENSE_RETRIEVAL=false`, `ENABLE_RERANKER=false` (`179.06 MB` peak RSS, zero paid API cost, optional Gemini `gemini-3.5-flash-lite` guarded by 8 RPM / 150K TPM / 350 RPD cross-process `QuotaManager`). Do **not** integrate Docling (`928.42 MB` RSS) or the 54-example logistic-regression classifier (`0.211` recall).
- **Final release candidate recommendation:** **Promote `phase22j-adaptive-semantics` into PR #25 (`phase22-accuracy-sprint`) after review**, as it achieves **`34/34` Phase 19B, `28/28` Phase 22C (`p22c-19` verified!), `10/10` NIKE, `22/22` Phase 22G, `17/17` adversarial, and `+40.0 pp` numerical / `+80.0 pp` unfamiliar raw-label accuracy on the blind 2026 J&J + Visa challenge** with zero new migrations and `179.06 MB` peak RSS.
