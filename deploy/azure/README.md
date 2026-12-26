# FinProof AI — Azure Container Apps Deployment Guide

Parallel deployment configuration for running the validated FinProof FastAPI backend (`backend/Dockerfile`, commit `dd069e8`) on **Azure Container Apps (Consumption Plan)** while keeping Render, Vercel, and Supabase completely unchanged.

> **Do not provision resources or switch the Vercel API URL until you explicitly approve the configuration and verify the parallel smoke test.**

## Local Tooling Status (verified 2026-12-26)

| Tool | Status | Note |
|---|---|---|
| Azure CLI (`az`) | **Not installed** | Install locally or use **Azure Cloud Shell** in portal.azure.com |
| Docker CLI | **Installed (`29.8.2`)** | Docker Desktop engine was stopped during Phase 22M inspection |
| Bicep validation | **Pending `az` / Cloud Shell** | Run `az bicep build --file deploy/azure/main.bicep` before deploying |

## Azure for Students Eligibility, Regions & Quotas

- **Credit:** $100 USD for 12 months (Azure for Students).
- **Allowed Regions Policy:** Student subscriptions enforce an uneditable Azure Policy (`Allowed resource deployment regions`, typically ~5 regions such as `eastus`, `northeurope`, `southeastasia`). Check your exact allowed list before picking `location`.
- **Quotas:** Student accounts have tight vCPU ceilings (commonly ~4 vCPUs total) and generally cannot request quota increases without upgrading to Pay-As-You-Go. Check quotas before deploying.
- **Registry Choice (Cost Control):**
  - **Recommended — GitHub Container Registry (`ghcr.io`):** Free for public/basic images (`enableAcr: false`). Preserves ~$5/mo of student credit.
  - **Optional — Azure Container Registry Basic (`enableAcr: true`):** ~$5/month (~$0.167/day, 10 GiB included, +~$0.10/GB/mo overage).

## Pricing & Resource Comparison (Consumption Plan)

Every Azure subscription receives a **monthly free grant**:
- **180,000 vCPU-seconds** (50 vCPU-hours)
- **360,000 GiB-seconds** (100 GiB-hours)
- **2,000,000 HTTP requests**

Beyond the free grant (typical US East pay-as-you-go rates):
- **Active vCPU:** ~$0.000024 / vCPU-second (~$0.0864 / vCPU-hour)
- **Active memory:** ~$0.000003 / GiB-second (~$0.0108 / GiB-hour)
- **Idle (if `minReplicas > 0`):** ~$0.000003 / vCPU-s + ~$0.000003 / GiB-s
- **HTTP requests:** $0.40 / million after first 2M
- **Scale-to-zero (`minReplicas: 0`):** **$0** when idle (cools down after ~300s of no traffic)

| Profile | vCPU / RAM | Measured Need | Free Grant Covers (active hrs/mo) | Est. Active Cost *after* Free Grant (per 10 hrs) | Always-On Idle Estimate (730 hrs/mo, if `minReplicas=1`) | Recommendation |
|---|---|---|---:|---:|---:|---|
| **Baseline (Recommended)** | **1 vCPU / 2 GiB** | Full-stack sparse RSS `~179 MB` (138p filing) | ~50 active hrs | ~$1.08 / 10 hrs | ~$12 / mo (minus free grant) | **GO — smallest comfortable tier with >10× RSS headroom** |
| Experimental ML | 2 vCPU / 4 GiB | BGE (`~239 MB` standalone) + reranker | ~25 active hrs | ~$2.16 / 10 hrs | ~$24 / mo (minus free grant) | Experimental only (`parameters.experimental.json`) |
| Oversized | 4 vCPU / 8 GiB | Only relevant for heavy Docling (`928 MB` RSS, `24.81 s/p` CPU) | ~12.5 active hrs | ~$4.32 / 10 hrs | ~$47 / mo (minus free grant) | **NO-GO** — burns student credits fast without fixing CPU latency |

*With `minReplicas: 0` and demo/hackathon traffic (typically <5 active hours/month), the baseline 1 vCPU / 2 GiB Container App is expected to cost **$0.00/mo** inside the Azure free grant (or ~$0–$5/mo total if you opt into ACR Basic).*

## Platform Limits & Operational Behavior

- **HTTP Ingress Timeout:** Envoy default **240 seconds (4 minutes)** — plenty for FinProof's ~40–75s large-PDF ingestion and <1.7s `/ask` latency.
- **Upload Body Size:** Container Apps Envoy ingress has no low hardcoded limit; FinProof enforces `MAX_UPLOAD_BYTES=26214400` (25 MiB) inside `Guard` and `pipeline.py` (no Dapr sidecar enabled).
- **Scale-to-Zero Cold Start:** First request after idle wakes a replica (~5–15s startup). Startup probe allows up to 60s (`12 × 5s`) before marking failed.
- **Single Worker Safety:** `backend/app/serve.py` runs one Uvicorn worker on port `10000` with `proxy_headers=False`. Setting `TRUST_PROXY=true` tells `Guard` to read the last `X-Forwarded-For` hop from Container Apps ingress. Keep `maxReplicas: 1` when `REDIS_URL` is unset so in-memory rate limits stay consistent.
- **Database & Storage:** Connects to existing Supabase PostgreSQL (pooler URI via secret `database-url`) and private Supabase Storage bucket (`supabase-service-key` secret). **Zero new Alembic migrations required** (schema stays at `e2f3a4b5c6d7`).

## Prerequisites & Commands (Run in Azure Cloud Shell or After Installing `az`)

```bash
# 1. Authenticate and inspect student subscription, allowed regions, and quotas
az login
az account show --query "{name:name,id:id,state:state}"
az policy assignment list --query "[?contains(displayName,'region') || contains(displayName,'location')].{name:displayName,allowed:parameters.listOfAllowedLocations.value}"
az containerapp env list-usages --location eastus --output table 2>/dev/null || true

# 2. Validate Bicep syntax
az bicep build --file deploy/azure/main.bicep

# 3. Pick one ALLOWED region from step 1 and create the resource group
LOCATION="<allowed-region>"   # e.g. eastus or southeastasia
RG="finproof-rg"
az group create --name "$RG" --location "$LOCATION"

# 4. Option A (Free, Recommended): Build & push backend/Dockerfile to GHCR
docker build -f backend/Dockerfile -t ghcr.io/abharadwaj09/finproof-api:dd069e8 .
docker push ghcr.io/abharadwaj09/finproof-api:dd069e8

#    Option B (Optional ~$5/mo): Build remotely using ACR Tasks (no local Docker needed)
# az acr create --resource-group "$RG" --name "<uniqueacrname>" --sku Basic --location "$LOCATION"
# az acr build --registry "<uniqueacrname>" --image finproof-api:dd069e8 -f backend/Dockerfile .

# 5. Deploy baseline parallel backend (pass secrets interactively, never commit them!)
az deployment group create \
  --resource-group "$RG" \
  --template-file deploy/azure/main.bicep \
  --parameters deploy/azure/parameters.baseline.json \
  --parameters \
    location="$LOCATION" \
    supabaseUrl="<https://YOUR_PROJECT.supabase.co>" \
    supabaseBucket="<PRIVATE_BUCKET_NAME>" \
    databaseUrl="<SUPABASE_POOLER_POSTGRES_URI>" \
    supabaseServiceKey="<SUPABASE_SERVICE_KEY>"
```

## Cost Controls & Budget Alerts

Set an Azure Budget alert immediately after creating the resource group:
- **Alert thresholds:** 25% ($25), 50% ($50), and 80% ($80) of the $100 student credit.
- Keep `minReplicas: 0`, `maxReplicas: 1`, `enableAcr: false`, `llmProvider: none`, `enableDenseRetrieval: false`, `enableReranker: false`.
- Keep Log Analytics retention at `30` days.

## Post-Deployment Parallel Smoke-Test Checklist

Run against the returned `appUrl` **before** changing Vercel's `NEXT_PUBLIC_API_URL`:

1. `GET /health` -> `200 {"status":"ok"}`
2. `GET /health/ready` -> `200 {"status":"ok"}` (verifies Supabase DB connectivity)
3. Existing 2 documents / 421 facts intact and readable (`GET /documents` with session/auth)
4. Private Supabase bucket upload & download works (rejects unauthenticated access)
5. Upload a small official PDF (<25 MiB) and confirm ingestion completes without timeout
6. Direct numerical lookup (`POST /ask`) returns `verified` with Decimal result
7. Adaptive raw-evidence recovery answers an unfamiliar line-item label accurately
8. Multi-hop calculation (margin / current ratio / YoY growth) replays identically
9. Citation highlighting returns valid 1-indexed page and bounding-box coordinates
10. Reproducible Python export endpoint returns valid executable script
11. Cross-session document isolation returns `404` for unauthorized session IDs
12. Expected refusal cases (wrong company, currency conversion, legal advice) return `insufficient_evidence`

## Experimental ML Configuration (Separate, Opt-In Only)

`deploy/azure/parameters.experimental.json` enables `ENABLE_DENSE_RETRIEVAL=true` and `ENABLE_RERANKER=true` on **2 vCPU / 4 GiB**. It is **not** recommended as the default:
- Phase 22J showed standalone `BAAI/bge-small-en-v1.5` uses `239.07 MB` RSS and dense-only matching had `12/13` hard-negative false positives.
- Phase 22I proved Docling (`TableFormer ACCURATE`, CPU) consumes **`928.42 MB` RSS** and **`24.81 s/page` warm CPU** (~55 min for a 135-page filing on CPU) — unacceptable latency even with more RAM.
- Always treat the sparse baseline (`parameters.baseline.json`) as the control group and compare accuracy, safety, latency, RSS, and cost before promoting any ML toggle.

## Rollback Procedure

- **Parallel deployment rollback (zero impact on Render/Vercel):** Leave Vercel pointing at `https://finproof.onrender.com` and delete the Azure test resource group:
  ```bash
  az group delete --name finproof-rg --yes --no-wait
  ```
- **In-place revision rollback (if already serving traffic):** Switch to `Multiple` revisions or redeploy the previous tagged image (`containerImage=ghcr.io/abharadwaj09/finproof-api:<prev-sha>`).
- **Database rollback:** None required — Phase 22L introduces **zero** Alembic migrations (`e2f3a4b5c6d7` unchanged).
