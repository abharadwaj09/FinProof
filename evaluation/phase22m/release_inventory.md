# FinProof AI — Verified Release Inventory (Phase 22M)

## Identity & URLs
- **Repository:** https://github.com/abharadwaj09/FinProof
- **Release branch:** `phase22l-entity-and-safety`
- **Implementation commit:** `dd069e8c28c6075c67b90ae1cde9993c7d9d925a` (`dd069e8`)
- **Evaluation artifacts commit:** `c9d89fe60caa28d5bde390ec7eb572d671893178` (`c9d89fe`)
- **Stable fallback branch:** `phase22-accuracy-sprint` @ `0ca2e80` (PR #25)
- **Production frontend (live, unchanged):** https://finproof-one.vercel.app
- **Production backend (live, unchanged):** https://finproof.onrender.com
- **Parallel Azure backend (live, verified Phase 22O):** https://finproof-backend.greenpebble-206bceae.uaenorth.azurecontainerapps.io (`uaenorth`, `1.0 vCPU / 2 GiB`, scale-to-zero, `adminUserEnabled: false`, read-only ACR token, no saved logs, `identity: null`)
- **Production Alembic revision:** `e2f3a4b5c6d7` (zero new migrations; 2 existing docs / 421 facts preserved)
- **Azure deployment files:** `deploy/azure/main.bicep`, `deploy/azure/patch-supabase-secrets.ps1`, `deploy/azure/README.md`

## Architecture Summary
1. **PDF Ingestion & Provenance:** PyMuPDF (`~91 MB` standalone RSS, `0.10 s/page` warm; `~179 MB` full-stack FastAPI RSS on 138p filing) extracts text, tables, multi-row/hierarchical headers, page footer scales, footnotes, and exact PDF bounding boxes. Docling (`928 MB` RSS, `24.81 s/page` CPU) and the low-recall classifier (`0.211` recall) are excluded from production.
2. **Generalized Entity Resolution:** `leading_brand_alias()` and `scope_problem(..., peer_companies=None)` resolve unambiguous short brand names while preventing peer collisions and rejecting wrong-company queries.
3. **Adaptive Evidence & Multi-Hop Recovery:** Unclassified financial rows are preserved and searched via `recover_unclassified_fact()` and `recover_multihop_operands()` with accounting-aware semantic hard-negative guards (gross vs net, cash CapEx vs additions, adjusted vs reported, trade vs broader receivables, operating CF vs cash generated from operations).
4. **Data-Grounded Answer-Type Safety:** Centralized intent routing (`classify_answer_type()`, `matches_extracted_numeric_label()`) prevents legal advice/outcome predictions and prevents numeric requests from being hijacked into verified narrative answers.
5. **Deterministic Calculation & Independent Verification:** Typed calculation AST, Decimal arithmetic, unit/currency/period/basis validation, restricted reproducible Python export, independent source-cell & bbox replay, and explicit abstention when evidence is insufficient.
6. **Optional LLM Mode:** Disabled by default (`LLM_PROVIDER=none`, `0` API calls, `$0.00`). Verified optional free-tier provider is `gemini-3.5-flash-lite` guarded by an atomic cross-process quota manager (`8 RPM`, `150K TPM`, `350 RPD`, 8s spacing).

## Installation & Local Verification Commands
```bash
# Backend
python -m venv .venv
source .venv/bin/activate  # or .venv\Scripts\Activate.ps1 on Windows
pip install -r backend/requirements.txt
cd backend && alembic upgrade head && uvicorn app.main:create_app --factory --port 8000

# Frontend
cd frontend && npm ci
NEXT_PUBLIC_API_URL=http://127.0.0.1:8000 npm run dev

# Verification checks
ruff check . && ruff format --check .
cd backend && pytest -q
cd frontend && npm test && npm run lint && npm run type-check && npm run build
```

## Core Dependencies
- **Backend (`backend/requirements.txt`):** `fastapi>=0.118`, `uvicorn>=0.34`, `SQLAlchemy>=2.0`, `alembic>=1.14`, `psycopg[binary]>=3.2`, `PyMuPDF>=1.26.7`, `httpx>=0.28`, `python-multipart>=0.0.22`, `PyJWT[crypto]>=2.12`, `redis>=5`, `python-dotenv>=1`, `fastembed>=0.10` (optional ML experiments; disabled by default).
- **Frontend:** Next.js `16.5.3` (App Router, webpack), React, TypeScript, Tailwind CSS, ESLint, Playwright.

## Environment Variable Names (No Secrets)
- **Core / Server:** `PORT`, `DATABASE_URL`, `UPLOAD_DIR`, `MAX_UPLOAD_BYTES`, `CALCULATION_MAX_DEPTH`, `ALLOWED_ORIGINS` (or `CORS_ORIGINS`), `TRUST_PROXY`, `SEED_ON_START`, `DURABLE_PROCESSING`, `PYTHON_DOTENV_DISABLED`
- **Storage:** `STORAGE_BACKEND` (`local` | `supabase`), `SUPABASE_URL`, `SUPABASE_BUCKET`, `SUPABASE_SERVICE_KEY`
- **Auth / Rate Limiting:** `REDIS_URL`, `OIDC_ISSUER`, `OIDC_AUDIENCE`, `OIDC_JWKS_URL`
- **AI / Retrieval (Production Defaults Disabled):** `LLM_PROVIDER` (`none`), `LLM_API_KEY`, `LLM_MODEL`, `LLM_TIMEOUT_SECONDS`, `LLM_MIN_INTERVAL_SECONDS`, `ENABLE_DENSE_RETRIEVAL` (`false`), `ENABLE_RERANKER` (`false`), `HYBRID_MAX_VECTORS_PER_DOC`
- **Frontend:** `NEXT_PUBLIC_API_URL`, `NEXT_PUBLIC_MOCK`

## Evaluation Artifacts & Verified Results

| Suite | Type | Artifact | Numerical | Refusals | Overall | Bad Verified | Citations / BBox |
|---|---|---|---:|---:|---:|---:|---:|
| **Phase 22L (Pfizer + ExxonMobil)** | **Fresh frozen, untouched** | `evaluation/phase22l/results_final_phase22l.json` | **15/16 (93.8%)** | 4/4 | **19/20 (95.0%)** | **0/20** | **18/18** |
| Phase 22H vs 22L baseline (Pfizer + ExxonMobil) | Frozen baseline | `evaluation/phase22l/results_final_phase22h.json` | 11/16 (68.8%) | 4/4 | 15/20 (75.0%) | 0/20 | 14/14 |
| Phase 22K (Cisco + Mastercard) | First pass (preserved) | `evaluation/phase22k/results_final_phase22k.json` | 9/16 (56.3%) | 4/4 | 13/20 (65.0%) | 1/20 | 12/14 |
| Phase 22K (Cisco + Mastercard) | Post-tuning (22L) | `evaluation/phase22k/results_final_post_tuning_phase22l.json` | 14/16 (87.5%) | 4/4 | 18/20 (90.0%) | 0/20 | 19/19 |
| Phase 22J (J&J + Visa) | Post-tuning (22L) | `evaluation/phase22j/results_fresh_phase22l_post_tuning.json` | 15/15 | 3/3 | 18/18 | 0/18 | 19/19 |
| Phase 22G (PepsiCo + Intel + Spotify) | First pass (preserved) | `evaluation/phase22g/results_deterministic.json` | 6/18 | 4/4 | 10/22 | 0/22 | — |
| Phase 22G (PepsiCo + Intel + Spotify) | Post-tuning (22L) | `evaluation/phase22g/results_deterministic_p22l_final.json` | 18/18 | 4/4 | 22/22 | 0/22 | 37/37 |
| Phase 22G Adversarial | Safety replay (22L) | `evaluation/phase22g/results_adversarial_p22l_final.json` | — | 17/17 | 17/17 | 0 critical | — |
| Phase 22C (P&G + Home Depot + Unilever) | First pass (preserved) | `evaluation/phase22c/results_config_A.json` | 0/22 | 6/6 | 6/28 | 0/28 | — |
| Phase 22C (P&G + Home Depot + Unilever) | Post-tuning (22L) | `evaluation/phase22c/results_config_A_p22l_final.json` | 22/22 | 6/6 | 28/28 | 0/28 | 43/43 |
| Phase 22E (NIKE) | Sanity replay (22L) | replay log | 7/7 | 3/3 | 10/10 | 0/10 | 13/13 |
| Phase 19B (KO + CAT + NVS) | Dev replay (22L) | replay log | 29/29 | 5/5 | 34/34 | 0/34 | 54/54 |
| **FinQA (Separate public benchmark)** | Frozen test split | preserved repo artifacts | **159/1,127** | — | — | — | — |

## Live Azure + Supabase Acceptance Results (Phase 22O)
- **Target:** `https://finproof-backend.greenpebble-206bceae.uaenorth.azurecontainerapps.io` (disposable session `phase22o-acceptance-20261226`, cleaned up via `DELETE` `204` -> `404`)
- `/health`: `200 OK` (`12.18s` cold start, `368.3 ms` warm) · `/health/ready` (Supabase PostgreSQL): `200 OK` (`203.4 ms`)
- CORS (`https://finproof-one.vercel.app`): `200 OK` exact origin · Spoofed `acct_` session guard: `401` · HTTP->HTTPS redirect: `301`
- Private Supabase PDF upload (`apple-10k.pdf`, 123p): `202` (`2.48s`) -> `ready` in **`6.42s`** · Owner PDF download: `200` (`1,134,245 bytes`) · Other session PDF/status: **`404`**
- Live Q&A (**9/9 PASS**): direct revenue (`USD 478,834 million`), total assets (`USD 404,548 million`), OCF (`USD 145,097 million`), unfamiliar raw label (`Vendor non trade receivables`: `USD 39,896 million`), operating margin (`33.01%`), YoY revenue growth (`15.06%`), wrong-company refusal (`Moderna`), currency FX refusal (`EUR`), legal-advice refusal — all citations with bounding boxes, `<1.5s` latency
- Render fallback (`https://finproof.onrender.com/health`): `200 OK`

## Known Limitations
- **Pre-existing Playwright E2E selector drift (31/45 failing, vs 32/45 on `main` @ `b238f61` and PR #25 @ `0ca2e80`):** All remaining failures in CI runs `51910960313` and `51910960351` are stale UI copy/selectors predating Phase 22L (zero new regressions; Phase 22K fixed `e2e/filing.spec.ts`, improving `13 passed -> 14 passed`). `backend-and-eval`, `windows-compatibility`, `frontend`, `PDF locations`, `ruff`, `pytest`, and `next build` all passed on `c9d89fe`.
- The untouched Pfizer/ExxonMobil frozen challenge covers 2 US GAAP SEC `ARS` filings (IFRS coverage is in Phase 22C Unilever and Phase 22G Spotify).
- Unfamiliar labels sharing entity/modifier words (e.g. `"alliance"` in `p22l-09`) or complex purchase-accounting phrases (`p22k-10`) may safely abstain rather than hallucinate.
- Live Gemini (`gemini-3.5-flash-lite`) is disabled by default; prior controlled comparison showed no gain when failures were upstream of LLM planning.
- Zero observed incorrectly verified answers on these developer-authored sets is not a universal guarantee on arbitrary PDFs.
- Public FinQA execution accuracy (`159/1,127`) is intentionally kept separate from custom PDF benchmarks.

## Demo-Ready Example Questions
1. **Direct lookup with bbox highlight:** "What was Pfizer's total revenue in FY2025?" -> `USD 62,579 million` (p.58)
2. **Unfamiliar raw-label adaptive recovery:** "What was Exxon Mobil's crude oil and product purchases in FY2025?" -> `USD 184,248 million` (p.79)
3. **Adaptive multi-hop calculation:** "What was Pfizer's current ratio in FY2025?" -> `1.16` (p.60, reproducible Python)
4. **YoY percentage change:** "What was Pfizer's revenue growth in FY2025 compared with FY2024?" -> `-1.65%` (p.58)
5. **Short brand entity resolution:** "What was Cisco's operating margin in FY2026?" -> `24.27%` (p.76)
6. **Hallucination-resistant refusals:**
   - Currency conversion: "What was Pfizer's FY2025 revenue in EUR?" -> refused (no FX conversion)
   - Legal advice: "Should Pfizer settle its pending litigation?" -> refused (legal advice guard)
   - Wrong company: "What was Moderna's FY2025 revenue?" -> refused

## Recommended Screenshots for Submission & Video
1. Library view with uploaded filings and private storage indicator.
2. Verified numerical answer showing exact source PDF page, highlighted bounding box, and formula breakdown.
3. Reproducible Python export modal / snippet for a multi-hop ratio or YoY growth question.
4. Side-by-side comparison / adaptive recovery of an unfamiliar raw-label line item.
5. Safe refusal response (legal-advice guard or unsupported currency conversion).
6. Benchmark / statements summary view.
