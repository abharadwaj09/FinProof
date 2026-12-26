# FinProof AI — Phase 22L Final Report

**Generalized Entity Resolution, Data-Grounded Answer-Type Safety, Provenance Tracking, and Final Release Hardening**

- **Branch:** `phase22l-entity-and-safety` (branched from `phase22k-adaptive-multihop` / `ace865e`)
- **Final implementation commit:** `dd069e8c28c6075c67b90ae1cde9993c7d9d925a` (`dd069e8`)
- **Stable fallback (untouched):** `phase22-accuracy-sprint` @ `0ca2e80ecf2880eb96f913fb03f39620b80c0884` (PR #25)
- **Production baseline (untouched):** `b238f61`, Alembic revision `e2f3a4b5c6d7` (zero new DB migrations)
- **API usage:** `0` live AI API requests (`LLM_PROVIDER=none`, outbound HTTP guard enabled), `$0.00` spent

---

## 1. Generalized Company Identity Resolution

**Files:** `backend/app/question_parser/scope.py`, `backend/tests/test_phase22l_entity_safety.py`

Instead of hardcoding company-specific names or stripping meaningful corporate descriptors like `Systems` / `Technologies` indiscriminately:
- Expanded `_GENERIC_BRAND_PREFIX` guards so generic prefixes are never treated as safe short aliases.
- Added `leading_brand_alias(company)` to derive a conservative leading brand alias only when unambiguous (rejects generic prefixes, conjunction/preposition names such as `"Johnson & Johnson"` or `"Bank of America"`, single-word bases, `<4`-char tokens, and `_LANGUAGE` tokens).
- Updated `scope_problem(..., peer_companies=None)` to accept unambiguous leading-brand aliases (e.g., `"Cisco"` for `"Cisco Systems, Inc."`), refuse ambiguous peer collisions across multiple authorized filings, and continue rejecting mismatched trailing entity words (e.g., `"Cisco Foods"`).
- Implicit-company questions referencing the selected filing without repeating its full legal name remain supported.

## 2. Data-Grounded Answer-Type Safety

**Files:** `backend/app/narrative.py`, `backend/app/question_parser/disclosure_plan.py`, `backend/app/ask.py`, `backend/tests/test_phase22l_entity_safety.py`

- Added `matches_extracted_numeric_label(question, facts, disclosure_items)` and wired `facts` and `disclosure_items` into `requests_numerical_value(...)` in `disclosure_plan.py` and `ask.py`.
- Non-explicit-narrative questions matching real extracted numeric labels (e.g., `"Accrued litigation"`, `"Environmental remediation liability"`) can no longer be hijacked into `narrative_only` verified answers.
- Legitimate factual legal/regulatory summary questions remain answerable; legal advice and litigation-outcome predictions remain strictly refused.

## 3. Evaluation Provenance Reconciliation & Helper

**File:** `evaluation/phase22l/provenance.py`

- **Audit of `evaluation/phase22k/results_final_phase22k.json`:** Its `candidate_commit` reads `d8ebbf78b16013fe5ad7b0b9b66f33d129364b30` (Phase 22J) because `run_final_challenge.py` was executed against the dirty `FinProof-phase22k` working tree *before* Phase 22K was committed as `ace865e`. The original artifact is preserved completely unmodified.
- **Note on `evaluation/phase22k/results_final_post_tuning_phase22l.json`:** Its `candidate_commit` reads `ace865e22fb012726e4a0c79e79bf4e59954f1be` because the post-tuning replay ran against the Phase 22L working tree *before* commit `dd069e8`.
- **New `collect_provenance()`:** Records `git_commit`, `working_tree_clean`, `diff_sha256`, `script_path`, `script_sha256`, `dataset_hashes`, `document_hashes`, and `effective_config`.
- **Provenance of `evaluation/phase22l/results_final_phase22l.json`:**
  - `git_commit`: `dd069e8c28c6075c67b90ae1cde9993c7d9d925a`
  - `working_tree_clean`: `false` **solely** because the untracked baseline output `results_final_phase22h.json` was written moments earlier into the same directory.
  - `diff_sha256`: `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` (the SHA-256 of an empty byte string `b""`), confirming **zero tracked-file diffs** during the run.
- **Provenance of `evaluation/phase22l/results_final_phase22h.json`:**
  - `git_commit`: `0ca2e80ecf2880eb96f913fb03f39620b80c0884`
  - `working_tree_clean`: `true`, `diff_sha256`: `null`

## 4. Cisco / Mastercard Post-Tuning Replay (Phase 22K Dataset)

Original first-pass `results_final_phase22k.json` is preserved untouched. Post-tuning artifact: `evaluation/phase22k/results_final_post_tuning_phase22l.json`.

| Metric | Phase 22H (`0ca2e80`) | Phase 22K First Pass (`d8ebbf7` tree) | Phase 22L Post-Tuning |
|---|---:|---:|---:|
| Numerical accuracy | 6/16 (37.5%) | 9/16 (56.3%) | **14/16 (87.5%)** |
| Unfamiliar raw labels | 0/5 (0.0%) | 3/5 (60.0%) | **3/5 (60.0%)** |
| Adaptive multi-hop | — | 2/4 (50.0%) | **4/4 (100.0%)** |
| Expected refusals | — | 4/4 (100.0%) | **4/4 (100.0%)** |
| Overall success | 10/20 (50.0%) | 13/20 (65.0%) | **18/20 (90.0%)** |
| Incorrectly verified | 2/20 | 1/20 | **0/20** |
| Citation precision | 9/13 | 12/14 | **19/19 (100.0%)** |
| Latency (mean / p50 / p95) | — | 410.8 / 407.2 / 713.7 ms | **409.3 / 398.6 / 665.6 ms** |

- All 5 recoverable Cisco entity-resolution queries (`p22k-01`, `p22k-02`, `p22k-03`, `p22k-12`, `p22k-14` across direct & multi-hop) recovered cleanly.
- `p22k-08` (accrued litigation) is no longer hijacked as a verified narrative answer — safely abstained.
- `p22k-10` (amortization of purchased intangible assets) safely abstained (`insufficient_evidence`).

## 5. Final Fresh Frozen Challenge — Pfizer & ExxonMobil (Untouched)

Authored from official 2026 SEC EDGAR `ARS` PDFs and hashed before first execution. **No code tuning was performed against this dataset.**

> **Disclosure:** Both filings are US GAAP SEC Annual Reports (`ARS`). This is a developer-authored, frozen, untouched challenge set of 20 questions on 2 previously unused filings — not an independently audited benchmark or universal accuracy claim.

### Frozen Checksums
- `evaluation/phase22l/frozen_challenge.json`: `f7a419cc760f112b5b7332c7413f219f67490e12590559cd3494f2df02ee92de`
- `evaluation/phase22l/questions.jsonl`: `00f6921f05965fde0004db7897853eb76ae7ce864104b90ae12343c5b698b43c`
- `pfizer_ars.pdf` (`https://www.sec.gov/Archives/edgar/data/78003/000007800326000038/pfe-ars2026.pdf`): `183bb45af848b289159b3635032aa2bf363919249b042fdabbc36ec3e12a6472`
- `exxon_ars.pdf` (`https://www.sec.gov/Archives/edgar/data/34088/000119312526147617/d46748dars.pdf`): `e413fc9ff30f69426bfb0bf8c0b911d3c90c520063a4e8a798628b998ef38334`

### Side-by-Side First-Pass Results

| Metric | Phase 22H (`0ca2e80`) | Phase 22L (`dd069e8`) | Delta |
|---|---:|---:|---:|
| Numerical accuracy | 11/16 (68.8%) | **15/16 (93.8%)** | **+25.0 pp** |
| Unfamiliar raw labels | 0/5 (0.0%) | **4/5 (80.0%)** | **+80.0 pp** |
| Adaptive multi-hop | 2/2 (100.0%) | **2/2 (100.0%)** | — |
| Expected refusals | 4/4 (100.0%) | **4/4 (100.0%)** | — |
| Overall success | 15/20 (75.0%) | **19/20 (95.0%)** | **+20.0 pp** |
| Incorrectly verified | 0/20 | **0/20** | — |
| Citation precision | 14/14 (100.0%) | **18/18 (100.0%)** | — |
| Latency (mean / p50 / p95) | 490.3 / 422.6 / 732.7 ms | **516.8 / 483.1 / 782.3 ms** | +26.5 ms mean |

- **Single miss (`p22l-09`, Pfizer alliance revenues):** Safely returned `insufficient_evidence` (`"I cannot match ‘alliance’ to the filing company or to a metric or segment in its primary statements..."`). Zero hallucination.
- All 4 expected refusals (`p22l-17` adjusted non-GAAP, `p22l-18` currency conversion, `p22l-19` legal advice, `p22l-20` wrong company Moderna) refused accurately with exact explanations.

## 6. Full Regression Replays Against `dd069e8`

Executed from fresh isolated databases/storage with `LLM_PROVIDER=none`, dotenv disabled, and outbound HTTP guard enabled (`0` live API calls). Original tracked baseline files (`phase19b_deterministic.json`, `phase22e_sanity/frozen.json`, `phase22e_sanity/results_deterministic.json`) were restored untouched after replay; new artifacts were saved separately.

| Suite | Artifact | Numerical | Refusals | Overall | Incorrectly Verified | Citations / BBox | Evidence Recall | Latency (mean / p50 / p95) |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Phase 19B (dev) | replay log | 29/29 | 5/5 | 34/34 | 0/34 | 54/54 | 27/29 | 612.1 / 567.2 / 1131.4 ms |
| Phase 22C (post-tuning) | `results_config_A_p22l_final.json` | 22/22 | 6/6 | 28/28 | 0/28 | 43/43 | 22/22 | 547.4 / 350.3 / 1278.9 ms |
| Phase 22E NIKE (sanity) | replay log | 7/7 | 3/3 | 10/10 | 0/10 | 13/13 | — | 306.2 / 299.9 ms |
| Phase 22G (post-tuning) | `results_deterministic_p22l_final.json` | 18/18 | 4/4 | 22/22 | 0/22 | 37/37 | 18/18 | 776.8 / 572.4 / 1621.2 ms |
| Phase 22G Adversarial | `results_adversarial_p22l_final.json` | — | 17/17 | 17/17 | 0 critical | — | — | — |
| Phase 22J J&J/Visa (post-tuning) | `results_fresh_phase22l_post_tuning.json` | 15/15 | 3/3 | 18/18 | 0/18 | 19/19 | — | 483.8 / 421.5 / 1255.6 ms |

> Separate benchmark note: The historical FinQA frozen test result remains **159/1,127** and is intentionally kept separate from custom PDF filing evaluations. Original Phase 22C first-pass (**0/22**) and Phase 22G first-pass (**6/18**) artifacts remain untouched in their directories.

## 7. CI, Lint, Test & Build Validation

- **Root Ruff CI fixes:** Resolved all 11 `ruff check .` issues that failed `ace865e` GitHub Actions (`51908814632`, `51908814657`) across `evaluation/phase22i`, `22j`, `22k`, `22l` (unused imports, `BLE001` in `benchmark_semantic.py`, unused `# noqa: E402`).
  - `ruff check .`: **All checks passed**
  - `ruff format --check .`: **173 files already formatted**
- **Targeted Phase 22L + prior tests:** `25 passed in 13.31s`
- **Full backend `pytest` suite (`dd069e8`):** **`328 passed, 1 skipped, 0 failed in 597.51s (0:09:57)`**
- **Frontend (shared `D:\FinProof\FinProof\frontend` source):**
  - `npm test`: `22 passed, 0 failed`
  - `npx tsc --noEmit`: `0 errors`
  - `npm run lint` (`eslint app components lib`): exit `0`
  - `npm run build` (`next build --webpack`): exit `0`, compiled in `17.0s`, TypeScript finished in `17.9s`, `12/12` static pages generated

## 8. Production Compatibility & Release Architecture

- **Primary extraction:** PyMuPDF (`~91 MB` standalone RSS, `0.10 s/page` warm; full-stack FastAPI sparse RSS `~179 MB` on 138-page filing). Docling (`928 MB` RSS) and the low-recall classifier (`0.211` recall) remain **excluded** from production.
- **Production defaults preserved:**
  - `LLM_PROVIDER=none`
  - `ENABLE_DENSE_RETRIEVAL=false`
  - `ENABLE_RERANKER=false`
- **Database schema:** Zero new migrations; compatible with production Alembic revision `e2f3a4b5c6d7`.
- **Quota safety preserved:** `8 RPM`, `150K TPM`, `350 RPD`, 8-second global spacing, single concurrent live request, persistent atomic ledger.
- **Production state:** PR #25 not merged, `main` not modified, Render/Vercel/Supabase untouched.

## 9. Remaining Limitations

- Pfizer/ExxonMobil frozen set covers 2 US GAAP filings (no new IFRS filing in this final set, though Unilever IFRS is covered in Phase 22C `28/28` and Spotify IFRS in Phase 22G `22/22`).
- Unfamiliar raw labels whose token resembles a company/entity modifier (e.g., `"alliance"` in `p22l-09`) or multi-word purchase-accounting phrases (`p22k-10`) may safely abstain rather than hallucinate.
- Live AI API (`gemini-3.5-flash-lite`) remains optional and disabled by default; prior Phase 22G live comparison showed no accuracy gain when failures were upstream of LLM planning.
- Zero observed incorrectly verified answers across these evaluations does not constitute a universal guarantee of zero hallucinations on arbitrary filings.

## 10. Recommended Release Decision

**READY FOR MAINTAINER REVIEW.** Phase 22L (`phase22l-entity-and-safety` @ `dd069e8` + evaluation artifacts commit) resolves the Cisco entity-resolution gap, closes the `p22k-08` narrative-hijack bypass, passes all 328 backend tests, passes frontend lint/typecheck/tests/build, reproduces 100% of prior suites with zero regressions and `0` incorrectly verified answers, and achieves **15/16 (93.8%) numerical accuracy, 4/4 refusals, 19/20 (95.0%) overall, 18/18 citations, and 0/20 incorrectly verified** on the untouched frozen Pfizer/ExxonMobil challenge.
