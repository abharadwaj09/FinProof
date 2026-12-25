# FinProof AI — Production Deployment & Migration Handoff

- **Release Branch:** `hackathon-release`
- **Base Release Tag:** `v1.0-rc1` (`4efaaa1`)
- **Production Targets:**
  - Frontend: `https://finproof-one.vercel.app` (Vercel)
  - Backend: `https://finproof.onrender.com` (Render Docker web service, `backend/Dockerfile`)
  - Database & Storage: Supabase PostgreSQL + private Storage (`documents` bucket)

> [!IMPORTANT]
> `backend/Dockerfile` strips `alembic` from the runtime image and starts `python -m app.serve` without running migrations. You **must** validate and execute Alembic migrations against Supabase **before** deploying the new Render backend or merging `hackathon-release` into `main`.

---

## 1. Pre-Migration Backup & Staging Check

1. **Take a Supabase backup / snapshot** in the Supabase Dashboard (**Database → Backups**) or via `pg_dump --format=custom --no-owner` before altering the schema.
2. **Validate on a disposable PostgreSQL 15+ instance first** (local Docker was unavailable during release preparation):
   ```bash
   export DATABASE_URL="postgresql://<user>:<encoded-password>@<disposable-pg-host>:5432/<db>"
   alembic -c backend/alembic.ini upgrade head
   alembic -c backend/alembic.ini current   # Expect: e2f3a4b5c6d7 (head)
   alembic -c backend/alembic.ini downgrade c092bb713dd0
   alembic -c backend/alembic.ini upgrade head
   ```
   Verify RLS policies on `documents`, `facts`, `disclosure_items`, `fact_disclosure_links`, and `evidence_embeddings`, plus cascading deletes and `X-Session-Id` isolation.

## 2. Production Alembic Migration Revisions

Production Supabase is currently at **`c092bb713dd0`**. Upgrading to **`e2f3a4b5c6d7 (head)`** applies:

1. `c092bb713dd0 -> d1a2b3c4e5f6`: Add `disclosure_items` and `fact_disclosure_links` tables (Phase 16B) with RLS policies.
2. `d1a2b3c4e5f6 -> e2f3a4b5c6d7`: Add document reporting metadata columns (`fiscal_year`, `fiscal_period_end`, `currency`, `reporting_scope`, `accounting_basis`, `source_provenance`, `disclosure_status`) and `evidence_embeddings` table (Phase 16C).

Run from a trusted Python 3.12 environment with `backend/requirements.txt` installed:
```bash
alembic -c backend/alembic.ini current
alembic -c backend/alembic.ini upgrade head
```

## 3. Required Environment Variables (Names Only)

### Render Backend (`finproof.onrender.com`)
- `DATABASE_URL` *(Secret — Supabase Session Pooler port 5432, `?sslmode=require`)*
- `SUPABASE_URL` (`https://<project-ref>.supabase.co`)
- `SUPABASE_SERVICE_KEY` *(Secret)*
- `SUPABASE_BUCKET` (`documents` — keep public access **off**)
- `STORAGE_BACKEND` (`supabase`)
- `ALLOWED_ORIGINS` (`https://finproof-one.vercel.app`)
- `TRUST_PROXY` (`true`)
- `MAX_UPLOAD_BYTES` (`26214400`)
- `CALCULATION_MAX_DEPTH` (`12`)
- `ENABLE_DENSE_RETRIEVAL` (`false` — required for Render 512 MB memory limit)
- `ENABLE_RERANKER` (`false` — required for Render 512 MB memory limit)
- `LLM_PROVIDER` — **Recommended `none` for public deployment** (see AI Quota note below); use `gemini` only for controlled demos
- `LLM_MODEL` (`gemini-2.5-flash` when `LLM_PROVIDER=gemini`)
- `LLM_API_KEY` *(Secret — omit when `LLM_PROVIDER=none`)*
- `LLM_MIN_INTERVAL_SECONDS` (`4.2` when `LLM_PROVIDER=gemini`)
- `LLM_TIMEOUT_SECONDS` (`8.0`)

> [!WARNING]
> **AI Quota Safeguard:** `backend/app/security.py` rate-limits `POST /ask` at `60` requests/minute per IP, whereas Gemini free tier allows `15` RPM / `500` RPD. Keep `LLM_PROVIDER=none` (deterministic rules + verified AST) on the public Render URL so unauthenticated traffic cannot exhaust your Gemini quota or send uploaded PDFs to external AI providers.

### Vercel Frontend (`finproof-one.vercel.app`)
- `NEXT_PUBLIC_API_URL` (`https://finproof.onrender.com`)
- `NEXT_PUBLIC_MOCK` (`0`)

## 4. Deployment Sequence

1. **Backup & Migrate Supabase** to `e2f3a4b5c6d7` (Sections 1–2).
2. **Merge `hackathon-release` → `main`** on GitHub after review.
3. **Deploy Render Backend** (Docker build context `.`, Dockerfile `./backend/Dockerfile`, health check `/health/ready`). Confirm `GET https://finproof.onrender.com/health/ready` returns `200 {"status":"ok"}`.
4. **Deploy Vercel Frontend** (`frontend/` root directory). Confirm `https://finproof-one.vercel.app` loads, Apple sample opens cleanly, and `/ask` + PDF highlight work end-to-end.

## 5. Rollback Procedure

1. **Application Rollback:** Revert Render & Vercel to the previous production deployment (or `git checkout 7f71592` on `main`).
2. **Database Rollback (only if required):**
   ```bash
   alembic -c backend/alembic.ini downgrade c092bb713dd0
   ```
   Or restore the pre-migration Supabase snapshot if data was modified.
