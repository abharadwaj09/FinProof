# FinProof AI — Azure Container Apps Deployment Guide (Phase 22N)

Targets the **already-provisioned** Azure for Students infrastructure without recreating resources or connecting persistent logs. Keep Render (`https://finproof.onrender.com`), Vercel (`https://finproof-one.vercel.app`), and Supabase (`e2f3a4b5c6d7`) unchanged until parallel validation succeeds.

## Existing Azure Infrastructure (Reused As-Is)

| Resource | Name | Region | Key Setting |
|---|---|---|---|
| Resource Group | `finproof-rg` | `centralindia` | Existing — **never delete** |
| Container Registry | `finproofacr` | `indiasouthcentral` | Basic SKU, `adminUserEnabled: false`, login server `finproofacr-hwbmanhedxeqg6a7.azurecr.io` |
| Log Analytics | `finproof-logs` | `indiasouthcentral` | Existing, **disconnected** (do not attach) |
| Container Apps Env | `finproof-env` | `uaenorth` | Consumption profile, `appLogsConfiguration.destination: null` (no saved logs) |
| Container App | `finproof-backend` | `uaenorth` | Updated **in place** via `main.bicep` or `az containerapp update` |

**Subscription policy allowed regions:** `eastasia`, `indonesiacentral`, `koreacentral`, `uaenorth`, `indiasouthcentral`. (`centralindia` and `southindia` failed Container Apps policy validation.)

## Cost Controls & Budget Plan (Estimates — NOT Actual Billed Usage)

- **Planned monthly budget alert:** **~INR 929 / month** (~$10–$11 USD estimate; configure alert email only after user supplies an approved recipient).
- **Existing ACR Basic (estimate, not free):** ~**$5 USD / month** (~$0.167/day, 10 GiB included) — already provisioned; do not create a second registry.
- **Container Apps Consumption (estimate):** Official published monthly free grant is 180,000 vCPU-s, 360,000 GiB-s, and 2M HTTP requests per subscription; beyond the free grant, standard active-rate estimates are ~$0.000024/vCPU-s and ~$0.000003/GiB-s. With `minReplicas: 0`, `maxReplicas: 1`, and demo traffic, Container Apps compute is estimated to remain near $0 (verify actual billed usage in Azure Cost Management — remaining student credit balance is not inferred here).
- **No saved logs:** `finproof-logs` remains disconnected so ingestion charges stay $0.
- **No paid AI APIs:** `LLM_PROVIDER=none`, `ENABLE_DENSE_RETRIEVAL=false`, `ENABLE_RERANKER=false`.

| Profile | vCPU / RAM | Measured Need | Role |
|---|---|---|---|
| **Baseline (Recommended)** | **1.0 vCPU / 2 GiB** | Full-stack sparse RSS `~179 MB` (138p filing) | Default (`parameters.baseline.json`) |
| Experimental ML | 2.0 vCPU / 4 GiB | BGE (`~239 MB` standalone) + reranker | Opt-in only (`parameters.experimental.json`); never default |

## Idempotent Update Workflow (Reuses `finproofacr` + `finproof-env` + `finproof-backend`)

```powershell
$az = "C:\Program Files\Microsoft SDKs\Azure\CLI2\wbin\az.cmd"
$acr = (& $az acr show -n finproofacr -g finproof-rg --query loginServer -o tsv)

# 1. Build Linux/amd64 image from repository root (release commit c3df9d1 / impl dd069e8)
docker build --platform linux/amd64 -f backend/Dockerfile -t "${acr}/finproof-backend:dd069e8" .

# 2. Authenticate and push to existing finproofacr (keep adminUserEnabled=false)
& $az acr login --name finproofacr
docker push "${acr}/finproof-backend:dd069e8"

# 3. Validate Bicep (does NOT create ACR, Log Analytics, or Environment)
& $az bicep build --file deploy/azure/main.bicep

# 4. Express environment note: Express does NOT support system-assigned managed
#    identities on apps or for ACR pull (ExpressSystemAssignedIdentityNotSupported /
#    ExpressRegistrySystemIdentityNotSupported). Omit `identity` completely and use
#    a least-privilege read-only ACR repository-scoped pull token (adminUserEnabled=false):
& $az acr scope-map create -n finproof-backend-read -r finproofacr --repository finproof-backend content/read metadata/read
$tok = (& $az acr token create -n finproof-backend-pull -r finproofacr --scope-map finproof-backend-read -o json) | ConvertFrom-Json
$acrPullPwd = $tok.credentials.passwords[0].value

# 5. Update finproof-backend in place (pass secrets interactively; never commit or share in chat!)
& $az deployment group create `
  --resource-group finproof-rg `
  --name finproof-phase22n-deploy `
  --template-file deploy/azure/main.bicep `
  --parameters deploy/azure/parameters.baseline.json `
  --parameters containerImage="${acr}/finproof-backend:dd069e8" `
    registryUsername="finproof-backend-pull" registryPassword="$acrPullPwd" `
    supabaseUrl="<SUPABASE_URL>" supabaseBucket="<PRIVATE_BUCKET>" `
    databaseUrl="<DATABASE_URL>" supabaseServiceKey="<SUPABASE_SERVICE_KEY>"

# 6. To add/rotate Supabase secrets later WITHOUT touching registries or identity:
pwsh -NoProfile -File .\deploy\azure\patch-supabase-secrets.ps1
```

## Safe Parallel Validation Rules

Because the parallel Azure backend connects to the **same Supabase database and private bucket** as Render:
- Use a dedicated test session ID and disposable test PDFs only.
- **Never** modify, overwrite, or delete the existing 2 production documents / 421 facts.
- **Never** run Alembic migrations (`e2f3a4b5c6d7` unchanged).
- Clean up **only** the specifically created test documents afterward.

## Rollback Procedure (Preserves `finproof-rg`, `finproof-env`, `finproofacr`, Render & Vercel)

- **Keep Render/Vercel untouched:** As long as Vercel's `NEXT_PUBLIC_API_URL` points to `https://finproof.onrender.com`, production users are unaffected.
- **Revert `finproof-backend` image to the previous tag or scaffold:**
  ```powershell
  & $az containerapp update -n finproof-backend -g finproof-rg --image "mcr.microsoft.com/k8se/quickstart:latest" --min-replicas 0 --max-replicas 1
  ```
- **Disable public ingress if needed:**
  ```powershell
  & $az containerapp ingress disable -n finproof-backend -g finproof-rg
  ```
- **Never delete `finproof-rg`**, `finproof-env`, or `finproofacr` during application rollback.
