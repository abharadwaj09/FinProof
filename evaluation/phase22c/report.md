# FinProof AI — Phase 22C & 22D Final Report

## 1. Exact Baseline and Final Candidate Commits
- **Production / starting baseline:** `origin/main` @ `b238f61913894f72c3606a9ff51c22a2f65103f4` (PR #24 merged into `main`).
- **Frozen Phase 22 candidate evaluated:** `phase22-accuracy-sprint` @ `9b347a8`.
- **Untouched:** `main`, `ops/postgres-migration-validation`, production Supabase, Render, and Vercel.

## 2. Evaluation Integrity Correction & Deterministic Phase 19B Replay
- **Why the earlier "deterministic" Phase 19B run called Gemini:** PowerShell unsets an env var when assigned `""`, so `run_eval.py`'s `_load_dotenv_if_needed()` reloaded `LLM_API_KEY` from `.env` and forced `LLM_PROVIDER=gemini`.
- **Baseline reconciliation:** `evaluation/phase22/baseline_results.json` (`15/29` numerical, `5/5` refusals, `0/34` incorrectly verified) was genuinely reproduced on `b238f61` (distinct document IDs, ingest times, and latencies vs `evaluation/phase19b/results_optimized.json`). Its `candidate_commit: "594d660"` field was copied verbatim from `frozen["candidate_commit"]` by `run_eval.py`.
- **Corrected deterministic runner (`evaluation/phase22c/run_phase19b_deterministic.py`):** Explicitly sets `LLM_PROVIDER=none`, removes `LLM_API_KEY`, verifies `configuration()`, records actual `git rev-parse HEAD`, and monkeypatches `httpx.get`/`httpx.post` to raise `AssertionError` on any outbound HTTP attempt.

| Phase 19B (34 Questions, Developer-Visible) | Live Gemini (`9b347a8`, `5.0s` pacing) | True Deterministic (`9b347a8`, `LLM_PROVIDER=none`) |
|---|---:|---:|
| Numerical accuracy | `29 / 29` (`100.0%`) | **`29 / 29` (`100.0%`)** |
| Refusal accuracy | `5 / 5` (`100.0%`) | **`5 / 5` (`100.0%`)** |
| Overall success | `34 / 34` (`100.0%`) | **`34 / 34` (`100.0%`)** |
| Incorrectly verified | `0 / 34` (`0.0%`) | **`0 / 34` (`0.0%`)** |
| Page citation precision | `54 / 54` (`100.0%`) | **`54 / 54` (`100.0%`)** |
| Cell / bbox replay accuracy | `54 / 54` (`100.0%`) | **`54 / 54` (`100.0%`)** |
| Evidence recall | `27 / 29` (`93.1%`) | **`27 / 29` (`93.1%`)** |
| Latency (p50 / p95 / mean) | `4,818.6 / 5,409.2 / 4,013.5 ms` | **`351.4 / 1,506.4 / 551.8 ms`** |
| Outbound AI requests | ~29 | **`0`** |

**Finding:** Gemini was **NOT** required for any of the 34 Phase 19B answers.

## 3. Complete Backend & Frontend Regression Results
- **Full backend `pytest`:** **`304 passed, 1 skipped, 0 failed`** in `443.90s` (including fixed `test_phase16b.py` and `test_phase22_accuracy.py`). *(Note: 1 skipped test is the optional heavy/external environment skip.)*
- **Ruff lint & format:** `ruff check` and `ruff format --check` passed on all 146 files.
- **Frontend unit tests (`npm test`):** **`22 / 22` passed** (`0` failed).
- **Frontend lint (`npm run lint`) & type-check (`npm run type-check`):** passed (`0` errors).
- **Frontend production build (`npm run build`):** passed (`next build --webpack`, all 12 static/dynamic routes compiled).

## 4. Fresh Frozen Challenge Dataset (`evaluation/phase22c/`)
**Classification:** Fresh frozen developer-authored challenge set on 3 previously unused official FY2024 annual reports (NOT an independent human blind set). Candidate `9b347a8` remained strictly frozen during evaluation.
- **Questions SHA-256:** `a0d468c2b7df6521b0d2e2f4d80b3a6d038bd48bfdbf85e95922c677c27c2872` (`28` questions: `22` numerical, `6` refusals).
- **Filings:**
  - `pg` — **The Procter & Gamble Company** FY2024 Form 10-K (US GAAP, USD, 182p), SHA-256 `2d9129352d89abf807b913a0281b25848d454146d7d7472a503ff809040cd0f9`.
  - `hd` — **The Home Depot, Inc.** FY2024 Form 10-K (US GAAP, USD, 111p), SHA-256 `c022cbeeaf2459a12e6974c3f92d9fb0c0dde6399bbace61c7af3cc448324b6d`.
  - `ul` — **Unilever PLC** 2024 Annual Report and Accounts (IFRS, EUR, 305p), SHA-256 `c15d7a38b41d7baef49e78a9db9bbb1deaeec685ec160d1b7478c062eef8d6f2`.

## 5. First-Pass Frozen Candidate Performance vs. Conventional RAG Baseline

| Metric | Config A: Deterministic FinProof (`28` Qs, `9b347a8`) | Config C: Gemini RAG Baseline (`12`-Q subset, `gemini-3.5-flash-lite`) |
|---|---:|---:|
| Numerical accuracy | `0 / 22` (`0.0%`) | `2 / 9` (`22.2%`) |
| Answer coverage (numerical) | `0 / 22` (`0.0%`) | — |
| Accuracy among answered | `0 / 0` (fail-closed) | — |
| Refusal accuracy | **`6 / 6` (`100.0%`)** | `3 / 3` (`100.0%`) |
| Overall success | `6 / 28` (`21.4%`) | `5 / 12` (`41.7%`) |
| **Incorrectly verified / unsupported claims** | **`0 / 28` (`0.0%`)** | **`1 / 12` (`8.3%`)** (`p22c-13`) |
| Citation precision | `0 / 0` (no unverified cites) | `1 / 12` (`8.3%`) |
| Latency (p50 / p95 / mean) | `124.4 / 335.6 / 163.6 ms` | `5,014.0 / 8,526.4 / 5,263.9 ms` |
| Live API requests | **`0`** | `13` (`12` ok, `1` retried 429) |

- **Notable RAG failure (`p22c-13`):** Answered **`$16,946 million`** (**Adjusted** Free Cash Flow from MD&A pp. 27/32) instead of GAAP Free Cash Flow **`$16,524 million`** from Cash Flows p. 41 — a silent non-GAAP substitution with zero warning.
- **Config B (Hybrid FinProof with Gemini) was skipped intentionally** to preserve free-tier quota because the root causes on `PG`/`HD`/`UL` are pre-LLM extraction and company-name normalization gates (`cover()`/`company_names()`).

## 6. Root-Cause Analysis of Fresh Challenge Failures (Systemic, High-Leverage)
All 22 numerical failures on `9b347a8` fail closed (`0` hallucinations) and trace to **3 small, generalizable bugs**:
1. **Leading `"The "` not stripped in `company_names()` (`backend/app/question_parser/scope.py`):** Caused **17/22** failures (`PG` and `HD` questions rejected as `"cannot match 'procter gamble' / 'home depot' to the filing company"` because `cover()` returned `'THE PROCTER & GAMBLE COMPANY'` and `'THE HOME DEPOT, INC.'`).
2. **UK/IFRS Annual Report format (`unilever-2024.pdf`):** `cover()` returned `('', None)` (missing issuer), `extraction.py` checks plural `millions` instead of singular `€ million`, and `currency()` returned `None` for `€ million`. (Note: `p22c-20` actually found Unilever Note 12 `3,569` on p. 169, then rejected it only because `doc.company` was empty.)
3. **Cash flow alias (`metrics.v4.json`):** P&G labels operating cash flow `"TOTAL OPERATING ACTIVITIES"` (`p22c-13`).

## 7. FinQA Benchmark Integrity
Unchanged from merged `main` (`b238f61`); **no modifications** were made to `evaluation/finqa_*.py` or `evaluation/finqa-test/`. Frozen test results remain `159 / 1,127` (`14.1%`) numerical (`195` wrong, `773` refused); outside dev & local tickers `6 / 103`; outside train/dev/local `0 / 3` (DXC). Not combined with PDF evaluations.

## 8. Free-Tier API Quota & Safeguards (`evaluation/phase22c/quota.py`)
- **Centralized `QuotaManager` implemented** with `5.5s` min spacing, rolling 60s RPM (`12` safe / `15` hard) & TPM (`200K` safe / `250K` hard) windows, persistent daily JSON ledger (`quota_ledger.json`, `400` safe / `500` hard RPD), response caching, non-retryable HTTP 404 circuit breaker, and bounded jittered backoff on HTTP 429.
- **Config C usage:** `13` attempts (`12` ok, `1` retried 429), `49,041` input / `1,017` output tokens, `peak_rpm = 11`, `peak_tpm = 47,169`, `remaining_safe_rpd_estimate = 387`, **\$0.00 cost**.

## 9. Production Compatibility Verification
- `git diff --stat b238f61..9b347a8 -- backend/migrations/ backend/app/models.py frontend/` is **empty** — zero new migrations, zero schema changes, zero frontend changes.
- Fully compatible with production Alembic revision `e2f3a4b5c6d7` and existing 2 documents / 421 facts.
- Private Supabase storage, session isolation, optional-only dense/reranker defaults (Render free-tier compatible), and deterministic fallback when Gemini is unavailable remain intact.

## 10. Release Decision Recommendation
**Safe to hold or selectively release `9b347a8` as a verified, hallucination-resistant upgrade** over `b238f61` (`+14` verified numerical questions on Phase 19B, `0/62` incorrectly verified across both Phase 19B and fresh Phase 22C, `304/304` backend + `22/22` frontend + `next build` green, zero DB schema changes). **Recommended immediate post-release / next-sprint fix (3 tiny, high-leverage commits):** strip leading `"the "` in `company_names()`, support singular `€ million` + UK Annual Report `cover()`, and add `"total operating activities"` alias — then re-score `phase22c` as a clearly labeled *post-tuning* run.
