# FinProof AI — Phase 22E Final Report (Generalization Recovery & Release Candidate)

## 1. Exact Starting & Final Commits
- **Starting production baseline:** `origin/main` @ `b238f61`
- **Previous frozen candidate:** `phase22-accuracy-sprint` @ `9b347a8` (eval artifacts @ `6051be6`)
- **Final local release candidate:** `phase22-accuracy-sprint` (this commit; `main`, `ops/postgres-migration-validation`, production Supabase, Render, and Vercel untouched)

## 2. Root Causes & Generalizable Changes Implemented
1. **Company normalization (`backend/app/question_parser/scope.py`):**
   - `company_names()` now strips leading corporate articles (`the`, `a`, `an`) and adds unambiguous `"&"` ↔ `"and"` normalized variants while keeping distinct companies strictly separated.
2. **UK/IFRS Annual Report & Accounts ingestion (`backend/app/filing.py`, `metrics.py`, `extraction.py`, `disclosures.py`, `verification/checks.py`):**
   - `cover()` detects `<Company> Annual Report and Accounts` cover disclaimers.
   - `currency()` supports unambiguous `EUR` (`€`/`EUR`/`euro`) and `GBP` (`£`/`GBP`/`pound sterling`) while rejecting mixed/ambiguous headers (`None`).
   - `units()`, `extraction.py`, `disclosures.py`, and `valid_unit()` support singular & plural scales (`thousand`/`thousands`, `million`/`millions`, `billion`/`billions`) and verify `EUR`/`GBP` PDF captions against extracted currency & scale.
3. **Financial statement aliases (`backend/app/metrics.v4.json`):**
   - Added `"turnover"` → `revenue`, `"trade and other current receivables"` / `"trade and other receivables"` → `receivables`, `"total operating activities"` / `"net cash flow from operating activities"` → `operating_cash_flow`, and `"purchase of property, plant and equipment"` → `capex`.
   - Preserved accounting distinction: `"Cash generated from operations"` and `"Cash flow from operating activities"` (pre-tax/interest subtotals) are NOT aliased to `operating_cash_flow`.
4. **API quota & cross-process atomicity (`evaluation/phase22c/quota.py`):**
   - Updated to **8 RPM, 150,000 TPM, 350 RPD, 8.0-second global spacing**, atomic temp-file `os.replace`, and cross-process file locking (`msvcrt` / `fcntl`).

## 3. Regression & Quality Checks
- **Full backend `pytest`:** **`308 passed, 1 skipped, 0 failed`** (`344.19s`).
- **Phase 22E new tests (`backend/tests/test_phase22e_generalization.py`):** **`4 passed`** (company normalization positive/negative, UK/IFRS cover/currency/scale/`valid_unit`, alias accounting distinctions, and **5-process simulated `QuotaManager` atomicity** with zero live API calls).
- **Ruff lint & format:** passed on all 151 files (`0` errors).
- **Frontend:** unchanged from `b238f61` (previously verified: `22/22` unit tests, `eslint`, `tsc --noEmit`, `next build --webpack` green).

## 4. Evaluation Results (100% Deterministic, `LLM_PROVIDER=none`, `0` Live API Calls)

| Benchmark | Numerical | Refusals | Overall | Incorrectly Verified | Citations & BBoxes | Latency (p50) |
|---|---:|---:|---:|---:|---:|---:|
| **Phase 19B** (34 Qs, dev-visible) | `29/29` (`100.0%`) | `5/5` (`100.0%`) | `34/34` (`100.0%`) | `0/34` (`0.0%`) | `54/54` (`100.0%`) | `150.2 ms` |
| **Phase 22C First-Pass** (`9b347a8`, preserved) | `0/22` (`0.0%`) | `6/6` (`100.0%`) | `6/28` (`21.4%`) | `0/28` (`0.0%`) | `0/0` | `124.4 ms` |
| **Phase 22C Post-Tuning** (28 Qs: PG, HD, UL) | **`21/22` (`95.5%`)** | **`6/6` (`100.0%`)** | **`27/28` (`96.4%`)** | **`0/28` (`0.0%`)** | **`42/42` (`100.0%`)** | `253.1 ms` |
| **Phase 22E Untouched Sanity** (10 Qs: **NIKE 10-K**) | **`7/7` (`100.0%`)** | **`3/3` (`100.0%`)** | **`10/10` (`100.0%`)** | **`0/10` (`0.0%`)** | **`13/13` (`100.0%`)** | `93.7 ms` |

- **Remaining Phase 22C miss (`p22c-19`):** P&G Note 10 commercial paper (`3,327`) failed closed (`insufficient_evidence`, `0` hallucinations) due to multi-line Note 10 header layout.
- **FinQA integrity:** Unchanged (`159/1,127` frozen test numerical; kept separate from PDF evaluations).
- **Live API usage in Phase 22E:** **`0` requests, `$0.00` cost**.

## 5. Production Compatibility & Release Recommendation
- `git diff --stat b238f61 -- backend/migrations/ backend/app/models.py frontend/` is **empty** (Alembic head `e2f3a4b5c6d7` unchanged, Render free-tier compatible, private Supabase & session isolation intact).
- **Release decision:** **RECOMMENDED FOR RELEASE** (pending ChatGPT review & explicit merge/deploy authorization).
