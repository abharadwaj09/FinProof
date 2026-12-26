# FinProof AI — Phase 22K: Adaptive Multi-Hop Evidence Recovery & Release Validation

## 1. Branch, Commits & Scope

- **Branch / worktree:** `phase22k-adaptive-multihop` (`D:\FinProof\FinProof-phase22k`)
- **Base commit:** `d8ebbf78b16013fe5ad7b0b9b66f33d129364b30` (`phase22j-adaptive-semantics`)
- **Protected fallback release candidate:** `0ca2e80` (`phase22-accuracy-sprint`, PR #25 — **untouched**)
- **Production state:** Untouched (`b238f61`, Alembic revision `e2f3a4b5c6d7`, zero new database migrations)
- **API usage & expenditure:** `0` live AI API calls (`LLM_PROVIDER=none`, outbound HTTP guard enabled), `$0.00` spent

## 2. Implemented Changes

### 2.1 Centralized Answer-Type Routing Guard (`p22j-09`)
- **`backend/app/narrative.py`**: Added `is_explicit_narrative_request()`, `requests_numerical_value()`, and `classify_answer_type()` separating `"legal_advice_refusal"`, `"combined"`, `"narrative"`, and `"numerical"`. Extended `_NARRATIVE_TRIGGER` with `describe|summarize|summary|what (did|does) ... say|report about`.
- **`backend/app/question_parser/disclosure_plan.py`**: Prevented `mode="narrative_only"` when `requests_numerical_value(question)` is `True` and `not is_explicit_narrative_request(question)`.
- **`backend/app/ask.py`**: Enforced a central guard on the `narrative_only` branch so a numerical question can never return `status="verified"` with `result=None` (refuses as `insufficient_evidence` instead).

### 2.2 Adaptive Multi-Hop Operand Recovery (`p22j-12`)
- **`backend/app/diagnostics.py`**: Added `_resolve_concept_operand()` and `recover_multihop_operands()` covering `operating_margin`, `gross_margin`, `net_margin`, `current_ratio`, `debt_to_equity`, two-period `percent_change`, and two-period `difference`. Missing operands fall back to canonical concept specs + scoped `recover_unclassified_fact()` + accounting semantic guards.
- **`backend/app/ask.py`**: Passes generated typed AST programs (`margin(...)`, `ratio(...)`, `percent_change(...)`, `subtract(...)`) straight through `run_program()`, independently verifying every operand against original PDF source text, bbox, period, currency, scale, scope, and Decimal calculation replay. Ambiguous ties refuse safely.

### 2.3 Semantic Hard-Negative Analysis & Diagnostics
- The Phase 22J `lexical_plus_guards` 4/13 false positives were caused by generic metadata tokens (`"income"`, `"balance"`, `"term"`, `"net"`, `"costs"`) matching across unrelated concepts (e.g., `"Long-term debt due after one year"` matching `"cash_and_equivalents"` via `"balance"` + `"term"`).
- Added `_fact_semantic_compatible()` guards for `current_vs_noncurrent`, `noncurrent_vs_current`, `provision_vs_settlement_payment`, `operating_cash_flow_vs_before_tax_interest`, and `trade_vs_broader_receivables`, plus existing `gross_vs_net`, `adjusted_vs_reported`, `segment_vs_consolidated`, and `cash_capex_vs_noncash_asset`.
- Verified `scope.py` `_GENERIC_BRAND_PREFIX` already protects generic prefixes (`american`, `general`, `united`, `national`, `standard`, `first`, `global`, `international`) from brand-shortening collisions.
- Upgraded `classify_refusal_reason()` to separate `evidence_not_located` from `confirmed_absence` (requiring absent fiscal year or zero non-company query terms across full page text).

## 3. Original vs. Post-Tuning J&J/Visa Results

Original Phase 22J artifacts (`evaluation/phase22j/results_fresh_phase22j.json`) are preserved unmodified. Post-tuning run (`evaluation/phase22j/results_fresh_phase22k_post_tuning.json`) is explicitly labeled as post-tuning (not blind generalization).

| Metric | Phase 22H (`0ca2e80`) | Phase 22J (`d8ebbf7`) | **Phase 22K Post-Tuning** |
|---|---:|---:|---:|
| Numerical accuracy | 7 / 15 | 13 / 15 | **15 / 15** |
| Unfamiliar raw labels | 0 / 5 | 4 / 5 | **5 / 5** |
| Refusal accuracy | 3 / 3 | 3 / 3 | **3 / 3** |
| Overall success | 10 / 18 | 16 / 18 | **18 / 18** |
| Incorrectly verified | 1 / 18 | 1 / 18 | **0 / 18** |
| Citation precision | 10 / 12 | 16 / 18 | **19 / 19** |

## 4. Final Fresh Frozen Blind Challenge (Cisco + Mastercard, 2026 SEC `ARS` PDFs)

Frozen before execution (`evaluation/phase22k/frozen_challenge.json` SHA-256 `5FC18084...`, `questions.jsonl` SHA-256 `6DC6D3CE...`). Zero tuning was performed on Cisco or Mastercard.

| Metric | Phase 22H (`0ca2e80`) | **Phase 22K (Blind)** | Delta |
|---|---:|---:|---:|
| **Numerical accuracy** | 6 / 16 (37.5%) | **9 / 16 (56.3%)** | **+18.8 pp** |
| **Unfamiliar raw-label accuracy** | 0 / 5 (0.0%) | **3 / 5 (60.0%)** | **+60.0 pp** |
| Adaptive multi-hop accuracy | 2 / 4 (50.0%) | **2 / 4 (50.0%)** | `0` |
| Refusal accuracy | 4 / 4 (100.0%) | **4 / 4 (100.0%)** | `0` |
| Overall success | 10 / 20 (50.0%) | **13 / 20 (65.0%)** | **+15.0 pp** |
| **Incorrectly verified** | 2 / 20 | **1 / 20** | **-50%** |
| **Citation precision** | 9 / 13 (69.2%) | **12 / 14 (85.7%)** | **+16.5 pp** |
| Mean query latency | 422.7 ms | **410.8 ms** | Faster |

- **Blindly fixed / recovered:** `p22k-07` (Mastercard FY2025 Provision for litigation `$504M` — Phase 22H wrongly routed to narrative Note text!), `p22k-09` (Mastercard FY2025 Advertising and marketing `$929M`), `p22k-11` (Cisco FY2026 Restructuring and other charges `$693M`).
- **Remaining blind misses (NOT tuned):**
  - **All 6 Cisco misses (`p22k-01/02/03/10/12/14`):** `"Cisco Systems, Inc."` did not normalize to `"cisco"` because `"systems"` is not stripped as a trailing corporate descriptor in `scope.py`.
  - **`p22k-08` (Mastercard accrued litigation):** `_NUMERICAL_REQUEST_RE` checked `"accrual"`/`"reserve"`/`"provision"`, not `"accrued"`, so it routed to Note 19 narrative text (`incorrectly_verified=1`, zero hallucinated numbers).
  - On **Mastercard alone**, Phase 22K achieved **`8/9` (`88.9%`) numerical + `2/2` refusals**.

## 5. Full Regression & Frontend Validation

| Suite | Exact Result |
|---|---|
| Full backend `pytest` | **`325 passed, 1 skipped, 0 failed`** (`565.70s`) |
| Ruff format & check | **`91 files already formatted, All checks passed!`** |
| Phase 19B deterministic | **`34 / 34`** (`29/29` num, `5/5` ref, `54/54` cites/bbox, `0/34` bad) |
| Phase 22C deterministic | **`28 / 28`** (`22/22` num, `6/6` ref, `43/43` cites/bbox, `22/22` recall, `0/28` bad) |
| Phase 22E NIKE sanity | **`10 / 10`** (`7/7` num, `3/3` ref, `13/13` cites/bbox, `0/10` bad) |
| Phase 22G post-tuning | **`22 / 22`** (`18/18` num, `4/4` ref, `37/37` cites/bbox, `0/22` bad) |
| Phase 22G adversarial safety | **`17 / 17`** (`0` critical) |
| Frontend unit tests (`npm test`) | **`22 passed, 0 failed`** |
| TypeScript (`tsc --noEmit`) | **Clean (0 errors)** |

### Playwright & CI Updates
- Updated stale UI copy & navigation selectors (preserving 100% of assertions) in `neutral.spec.ts`, `filing.spec.ts`, `p8.spec.ts`, `p8-mobile.spec.ts`, `benchmark.spec.ts`, plus `multihop.spec.ts`, `phase16b.spec.ts`, and `phase16c.spec.ts` (from Phase 22J).
- Note: Live Chromium Playwright E2E could not be executed in the `FinProof-phase22k` worktree because `node_modules` is only installed in the primary workspace; GitHub Actions on the pushed branch will execute the full Playwright & `quality.yml` workflows.

## 6. Runtime Memory, Production Compatibility & Recommendation

- **Production configuration (default, zero new migrations):** `LLM_PROVIDER=none`, `ENABLE_DENSE_RETRIEVAL=false`, `ENABLE_RERANKER=false`.
- **Memory & latency:** Full-stack sparse FastAPI + SQLite + 138-page PDF ingest + `/ask` measured **`179.06 MB` peak RSS** in Phase 22J (fits within Render's 512 MB free tier with ~333 MB headroom). Do not integrate Docling (`928.42 MB` RSS) or the 54-example logistic-regression classifier (`0.211` recall).
- **Recommended next steps before final submission:** Strip `"systems"` in `scope.py` (with generic collision guard) and add `"accrued"` to `_NUMERICAL_REQUEST_RE` in `narrative.py` only if doing one tiny follow-up polish before 3:00 PM IST freeze; otherwise promote `phase22k-adaptive-multihop` into PR #25 after review of GitHub CI checks.
