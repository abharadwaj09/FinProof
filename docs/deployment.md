# Deploy FinProof

Use a single Render Docker web service in Singapore, a Vercel project and
the existing Supabase project in Mumbai. The schema is already at
`c092bb713dd0`. Do not replay [the SQL archive](supabase_migration.sql).
Check **Storage → documents → Settings** in Supabase. Keep public access
off and allow PDF uploads up to at least 25 MiB. Leave RLS enabled.

## 1. Deploy the backend

1. In Render choose **New → Web Service → Git Provider**, connect GitHub
   and select **abharadwaj09/FinProof**. Choose the branch containing this
   change (`main` after merge). Choose **Singapore** and **Docker**.
2. Leave **Root Directory** empty. Set **Dockerfile Path** to
   `./backend/Dockerfile` and **Docker Build Context Directory** to `.`.
   Leave the Docker command override blank. The image uses Python 3.12,
   a non-root user, one Uvicorn worker and Render's injected port.
3. Choose **Free** for a demo. Under **Environment** add the backend
   variables below. Enter secrets directly in the host's environment
   settings. Do not set them as Docker build arguments. Initially use
   `https://frontend.example.invalid` for the allowed origin.
4. Open **Advanced**, set **Health Check Path** to `/health` and click
   **Deploy Web Service**. Wait for **Live**. Copy the HTTPS service origin.
   Visit `/health` and `/health/ready` on it. Both should return
   `{"status":"ok"}`. Only readiness runs a database query. Neither
   endpoint verifies storage or the schema.

| Render variable | Secret | Setting |
| --- | --- | --- |
| DATABASE_URL | Yes | Supabase Connect → Session pooler, port 5432, URL-encoded password and TLS. Use `postgresql://<user>:<encoded-password>@<pooler-host>:5432/postgres?sslmode=require` |
| SUPABASE_SERVICE_KEY | Yes | Server secret key or service role key |
| SUPABASE_URL | No, backend only | `https://<project-ref>.supabase.co` |
| SUPABASE_BUCKET | No | `documents` |
| STORAGE_BACKEND | No | `supabase` |
| SEED_ON_START | No | Leave unset except for the one-time seed below |
| TRUST_PROXY | No | `true` only behind trusted Render ingress |
| ALLOWED_ORIGINS | No | Comma-separated exact browser origins, no paths, trailing slashes or wildcards |
| MAX_UPLOAD_BYTES | No | `26214400`. Can lower the 25 MiB ceiling |
| CALCULATION_MAX_DEPTH | No | `12` |
| UPLOAD_DIR | No | Local disk only. Leave unset |
| PORT | No | Render supplies it. Container default 10000 |
| RENDER_GIT_COMMIT | No | Render supplies the benchmark revision |
| LLM_PROVIDER, LLM_MODEL | No | Optional. Leave unset for rules |
| LLM_API_KEY | Yes | Optional. Leave unset for rules |

Do not set legacy `CORS_ORIGINS` (fallback only), `BENCHMARK_PDF`
(internal offline worker path) or `PYTHON_DOTENV_DISABLED` (set by image).
The build context is the repository root. The only PDF exception in
`.dockerignore` is `datasets/reports/apple-10k.pdf`. The Dockerfile copies
that exact file to `/srv/datasets/reports/apple-10k.pdf`. Both the seed
and offline benchmark check its checksum. New run files live on ephemeral disk.
The recorded results ship with the image.

## 2. Seed once on Render

1. After the new image is live, open the service in Render. Go to
   **Environment → Edit → Add Environment Variable**. Set `SEED_ON_START`
   to `true` once. Save and deploy. Keep the existing database and
   private storage settings in place.
2. In **Logs** look for `demo seed started`, then `demo seed done`.
   Seeding runs on a background thread. A healthy server can still be
   indexing. If you see `demo seed failed`, check the database schema,
   session pooler and private bucket settings before redeploying.
3. Verify the PDF in Supabase **Storage → documents** and the rows in
   **Table Editor → documents** and **facts**. Then delete `SEED_ON_START`
   in Render and save. The next deployment keeps the stored demo.

Overlapping starts serialize on a PostgreSQL transaction advisory lock.
If a server stops during extraction, a later enabled start can resume by
restarting extraction on the existing document. A completed seed checks
the stored file and facts without repeating extraction. The offline
benchmark worker always disables startup seeding.

### Alternative for a trusted computer

Skip this alternative if the Render seed succeeded.

After the backend is live, open Bash in a trusted checkout of the same
revision with Python 3.12. The three prompts use hidden input in a
subshell. Enter each value at its prompt, never in a command or a file.
Use the same project and session pooler as Render. The subshell discards
its environment when it exits.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
(
  set +x
  for name in DATABASE_URL SUPABASE_URL SUPABASE_SERVICE_KEY; do
    read -r -s -p "$name: " "$name" || exit 1
    printf '\n'
    export "$name"
  done
  python scripts/seed_demo.py
)
```

Expect `Apple demo ready.` The script requires all three variables, verifies
the repository PDF checksum, uses the private `documents` bucket and
extracts the facts. Running it twice reuses the object and document.
Run one copy at a time. This command does not run migrations.

**Load the Apple demo** and the first question without a selection request
`GET /documents/demo` with the browser session header. The API finds the
ready document by reserved owner and checksum. It grants read access to
that filing only. Removing it from the Library clears the local selection.
Private uploads still require the owning session for every operation.
With Supabase and no ready seed the API returns 503 `demo_unavailable`
with instructions to upload a report or have the operator seed the demo.
With local storage an absent seed returns null and the browser can upload
the bundled example.

## 3. Deploy the frontend

1. In Vercel select **Add New → Project → Import Git Repository**.
   Select FinProof. Choose the **Next.js** preset. Set **Root Directory**
   to `frontend`. Enable **Include files outside the root directory in
   the Build Step** for the demo assets, docs and archived results.
2. Select Node.js **24.x** in **Settings → Build and Deployment**.
   Use `npm ci` and `npm run build`, with the default output directory.
   Use the same revision as Render.
3. Under **Environment Variables** add only the following public values.
   Set **NEXT_PUBLIC_API_URL** to the Render origin, such as
   `https://backend.example.invalid`, and **NEXT_PUBLIC_MOCK** to `0`.
   Neither is secret. Never add provider keys or database or storage
   configuration to Vercel. Click **Deploy**. Rebuild after changing either.
4. Copy the stable production origin. In Render open **Environment → Edit**,
   replace **ALLOWED_ORIGINS** with that origin and click **Save and deploy**.
   Add any trusted preview origins individually. Wait for readiness.

## 4. Check the release

From the activated Python environment replace the two origins below.
Use canonical HTTPS addresses without redirects or credentials.

```bash
python scripts/smoke_deployed.py https://backend.example.invalid https://frontend.example.invalid
```

Each check prints PASS or FAIL. Any failure exits nonzero. The script
checks both probes, the Library, the verified FY2026 margin, and a fresh
in-memory PDF. It attempts deletion in a finally block and verifies that
the status and PDF routes return 404. If cleanup fails, inspect the new
`smoke-` document and its object before retrying. Also open the Library
in a browser to confirm CORS, load the demo and follow a figure to the PDF.

## Troubleshooting

- Render Free spins down after about 15 idle minutes. Waking can take
  around a minute. The browser shares readiness probes, shows a wake
  notice and stops after one minute. Retry once the service is ready.
  Writes are never automatically replayed.
- A healthy service with readiness 503 needs a working pooler URI. Check
  the region, project user, password encoding and TLS. For seed failures
  check the schema head, private bucket name and server credential.
- For browser connection errors check both exact origins, redeploy Vercel
  after changing the API origin and check Render's allowed list.
  The static CSP allows inline Next bootstrap and styles. It denies
  framing and limits connections to the app and configured API.
- On 429 wait a minute. Per-IP windows allow 60 asks, 30 uploads and
  10 benchmark attempts per minute. The existing worker also allows
  one run per minute across the service. Limits reset on restart. Use
  shared enforcement before scaling beyond one worker. Leave trust off
  locally. With trust enabled, ingress must append the real client IP
  on the right of X-Forwarded-For and prevent direct connections.
- A 413 means reduce the PDF size. A 415 needs a real PDF signature.
  Never log request headers, service credentials, connection strings or
  session IDs. The container suppresses access logs and driver traces.

## Reproduce the local Statements audit

Use Linux with Chromium at `/usr/bin/chromium`, Node 24 and a clean
local database. Activate the virtual environment from the README.
In one terminal run the following from the repository root.

```bash
export STORAGE_BACKEND=local DATABASE_URL=sqlite:////tmp/p9deploy.db UPLOAD_DIR=/tmp/p9uploads
cd backend
alembic upgrade head
python -m app.seed
PORT=8000 python -m app.serve
```

In a second terminal run `cd frontend && npm run build && npx next start`.
In a third terminal run the following from the repository root.

```bash
cd frontend
npm install --prefix /tmp/lh8 lighthouse@13.9.1
cp scripts/statements-lighthouse.mjs /tmp/lh8/statement.mjs
node /tmp/lh8/statement.mjs
```

Use only for the local app in an isolated environment. The helper uses
headless Chromium without its sandbox. It selects the Apple demo, visits
Statements, waits for a revenue row, and keeps browser storage for the
Lighthouse navigation. Check `/tmp/statement-final.jpg` for the charts
and `/tmp/statements-lh.json` for timings. At the baseline commit
`2aab404`, start the API with
`uvicorn app.main:create_app --factory --no-access-log` after migration
instead of seeding and running the new entry point. Use the same helper
with a clean browser profile. Baseline demo selection uploads the filing.

| Local mobile audit, one run per revision | Before | After |
| --- | ---: | ---: |
| Performance | 78 | 93 |
| Accessibility | 100 | 100 |
| Best practices | 100 | 100 |
| Largest contentful paint | 3.3 s | 1.7 s |
| Total blocking time | 540 ms | 320 ms |
| Cumulative layout shift | 0 | 0 |
| Facts and batch transfer, combined bytes | 322,799 | 32,698 |

The historical 48 was not reproduced. Scores vary with load. The API
now compresses both large JSON responses. Rows appear before batch
verification finishes and pending changes say “Checking…”. Chart code
loads alongside facts. PDF controls load on demand. The table keeps
native semantics and a small set of rows for the selected statement.
Local fonts already use swap. Neither baseline layout shift nor fonts
showed a need for replacement. Main-thread work during chart rendering
remains a cost. These measurements exclude hosted latency and cold starts.

## Optional services

The default remains anonymous sessions, in-process processing and local
limits. Enable these options separately in staging. No migration is
required. Do not use preview builds with production accounts.

### Provider-managed accounts

1. Register a public browser client with an HTTPS OpenID Connect issuer.
   Use authorization code with PKCE and the exact frontend origin plus
   trailing slash as the redirect URI. Allow that origin for discovery
   and token requests. Use same-origin issuer and token endpoints for
   the frontend content security policy.
2. Register a separate API audience. Configure the provider to issue
   short-lived RS256 JWT access tokens for that audience including sub,
   iat and exp. Do not use the SPA client ID as the API audience.
3. On the API set OIDC_ISSUER (exact issuer), OIDC_AUDIENCE (API)
   and OIDC_JWKS_URL (trusted HTTPS key set). All are identifiers or
   public endpoints. Configure all three together. Requests outside
   health checks require a valid token. Anonymous libraries are separate
   and do not migrate automatically.
4. Build the frontend with NEXT_PUBLIC_OIDC_ISSUER,
   NEXT_PUBLIC_OIDC_CLIENT_ID and NEXT_PUBLIC_OIDC_SCOPE (openid profile
   plus the provider's API scope). These are public. Never add a client
   secret. Keep mock mode off.
5. Sign in, upload a filing and ask a question. Check saved answers
   after signing back in. Verify a second account cannot access it.
   Sign-out clears local FinProof state in this tab. End the provider
   session separately on shared computers. Reauthenticate on expiry.
   Account history stores questions and answer sentences on private
   uploads until document deletion. The UI returns the latest 50.
   The public demo has no shared history.

Tests use signed local tokens and a simulated key service. Validate
provider discovery, grants and logout on the intended host before use.

### Job recovery and rate limits

Drain active uploads before switching processing modes. Set
DURABLE_PROCESSING=true on every API instance and worker. Run
`python -m app.jobs` from backend as a separate long-running process
with the same database, storage and extraction settings. Keep the worker
running or uploads will stay queued. The worker scans document status
and resumes interrupted processing. One processor holds a database lock
at a time. Use a shared PostgreSQL database and storage in deployment.
SQLite uses a local sidecar lock file. Failed jobs still require review.
This protects the document pipeline, not benchmark runs.

Set REDIS_URL (secret, use rediss with a dedicated Redis 7+ service)
on every API replica for shared limits. The API returns 503 on Redis
failure for limited routes. Leave it unset for per-process limits.
Tests cover SQLite recovery and simulated shared limits. PostgreSQL
worker failover and real Redis connectivity require staging validation.

### Monitoring and checks

Under GitHub Actions repository variables, optionally set
FINPROOF_HEALTH_ORIGIN to the public HTTPS API origin without credentials.
After merge the Service health workflow checks both probes hourly.
Enable GitHub Actions failure notifications and verify delivery.
Probing a sleeping host can wake it. Unset the variable to skip it.

For a local concurrency check only, run
`python scripts/check_service.py http://127.0.0.1:8000 --count 100 --workers 8`.
The development run on port 8151 returned 100/100 for health and
100/100 for readiness with p95 of 23.7 ms and 14.9 ms respectively.
This exercises probes only and says nothing about upload or QA throughput.

Application checks run on pushes and pull requests. They exercise the
backend, frontend, OCR, browser flow and Docker build without deployment
credentials. Configure required status checks separately. The workflow
does not publish images or deploy services.
