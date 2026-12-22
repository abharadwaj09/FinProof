# Supabase setup and verification

## Configure a staging project

1. Use a dedicated staging project. In **Connect**, select **Session pooler**,
   copy the PostgreSQL URI on port 5432 and replace the password placeholder
   with the URL-encoded database password. Use the pooler's host and
   `postgres.<project-ref>` username. Require TLS with `sslmode=require`
   or use `verify-full` with the project's trusted certificate.
2. In **Storage**, create a private bucket named `finproof-pdfs`. Leave
   **Public bucket** off. Allow PDF uploads and set the size limit at least
   as high as `MAX_UPLOAD_BYTES`. Do not grant client access. Review
   `storage.objects` and `storage.buckets` policies for broad grants to
   public, anon or authenticated roles that might include this bucket.
3. In the **backend host's** secret manager, inject these environment
   variables into the API, worker and migration job as needed. Keep secrets
   out of files, command histories, logs and frontend builds.

   | Variable | Value |
   | --- | --- |
   | `DATABASE_URL` | Session pooler URI from step 1. Both `postgresql://` and `postgresql+psycopg://` use psycopg 3. |
   | `STORAGE_BACKEND` | `supabase` |
   | `SUPABASE_URL` | HTTPS project URL from the dashboard, without a path |
   | `SUPABASE_SERVICE_KEY` | Server secret key or legacy service_role JWT from API Keys |
   | `SUPABASE_BUCKET` | `finproof-pdfs` |

   Never prefix a key with `NEXT_PUBLIC_`. The browser needs only the
   FinProof API origin. The API checks bucket privacy and uses authenticated
   server requests. It materializes a temporary file per download for PDF
   processing and byte ranges. Provide writable temporary disk space.
   The bundled Apple demo stays in `datasets/reports/apple-10k.pdf`.
   Changing storage backends does not copy existing objects. Migrate them
   under the same `<document_id>.pdf` names before switching an existing app.

## Test the session pooler

Use a backend shell with the staging environment already injected. From
the repository root, run the following with Python 3.12.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
cd backend
pytest --postgres -s -q tests/test_foundation.py
pytest --postgres
alembic upgrade head
alembic current
```

The test login must be able to create schemas, grant access and switch
to `anon`. Supabase provides this role. For a fresh standalone PostgreSQL
test cluster only, create it as an administrator if absent with
`CREATE ROLE anon NOLOGIN NOBYPASSRLS;`. Each database fixture creates
a random schema, sets its search path exclusively to that schema and
removes it afterward. The round trip applies each revision individually
in both directions. Never downgrade the deployed schema to run a test.

The populated-table test grants SELECT in a transaction, switches to
`anon`, checks RLS is active with no policies, and expects zero visible
rows on all five tables. The transaction rolls back. SQLite remains the
default for plain `pytest`. Tests use local files except for mocked storage
requests. The offline benchmark sandbox keeps its own temporary SQLite DB.

The deployed backend must own the app tables or bypass RLS. The database
login is distinct from the Storage API key. No client policies are needed.
After migrating, run this in the staging SQL editor. Expect five rows,
all with RLS enabled and zero policies. Investigate any extra policies
before serving traffic. Supabase-managed schemas are outside the migration.

```sql
SELECT c.relname, c.relrowsecurity, count(p.oid) AS policies
FROM pg_class c
LEFT JOIN pg_policy p ON p.polrelid = c.oid
WHERE c.relnamespace = 'public'::regnamespace
  AND c.relname IN ('documents', 'facts', 'fact_relations',
                    'query_traces', 'alembic_version')
GROUP BY c.relname, c.relrowsecurity;
```

## Exercise the private bucket

Run this from the same `backend/` shell against staging. It uses the real
FastAPI app and configured storage, creates one document in a fresh
session and deletes that document. Expect a ready filing, matching bytes,
no redirect, rejected access without ownership and a successful delete.
Check the bucket in the dashboard for the absence of the printed object
name after deletion.

```sh
python - <<'PY'
import os
from uuid import uuid4
from fastapi.testclient import TestClient
from app.main import create_app
from app.seed import REPORT

assert os.environ["STORAGE_BACKEND"] == "supabase"
owner = {"X-Session-Id": uuid4().hex}
other = {"X-Session-Id": uuid4().hex}
with TestClient(create_app(), follow_redirects=False) as api:
    data = REPORT.read_bytes()
    result = api.post("/documents", headers=owner,
                      files={"file": (REPORT.name, data, "application/pdf")},
                      data={"company": "Apple Inc."})
    assert result.status_code == 202, result.status_code
    key = result.json()["document_id"]
    print("Test object", key + ".pdf")
    route = "/documents/" + key
    try:
        assert api.get(route + "/status", headers=owner).json()["stage"] == "ready"
        assert api.get(route + "/pdf").status_code == 422
        assert api.get(route + "/pdf", headers=other).status_code == 404
        pdf = api.get(route + "/pdf", headers=owner)
        assert pdf.status_code == 200 and pdf.content == data
        assert "location" not in pdf.headers
        assert api.delete(route, headers=other).status_code == 404
    finally:
        assert api.delete(route, headers=owner).status_code == 204
    assert api.get(route + "/pdf", headers=owner).status_code == 404
    print("Private PDF lifecycle passed")
PY
```

On production, configure separate secrets and a separate private bucket.
Back up existing data, run only `alembic upgrade head` and start the API
with `uvicorn app.main:create_app --factory`. The database and object store
do not share a transaction. Reconcile object names with document IDs after
an interrupted write or delete.
