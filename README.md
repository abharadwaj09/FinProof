# FinProof AI

An AI financial analyst that answers questions about annual reports, computes reproducible calculations, and shows the exact page and figure behind every number.

Status: Phase 2A. The backend accepts and indexes text-based PDFs.
The workspace shows empty states until the upload UI is connected. See
[the API contract](docs/api_contract.md) for implemented and proposed routes and
[the design notes](docs/DESIGN.md) for the approved palette and typography.

## Local setup

Use Bash, Make, Python 3.12 with venv, Node.js 24 and npm. Run from the repository root.

```sh
./scripts/setup.sh
cp -n .env.example .env
source .venv/bin/activate
cd backend
alembic upgrade head
cd ..
```

SQLite defaults to backend/finproof.db. For PostgreSQL, set DATABASE_URL
in the root .env to a postgresql+psycopg URL for an existing database
before migrating. Exported variables take precedence.

## Development

```sh
make run
```

This applies migrations and starts Uvicorn on port 8000 and Next.js on
port 3000. Open /library or /design on the frontend. In another terminal
check the API with `curl -fsS http://localhost:8000/health`. Expect
`{"status":"ok"}`. Stop both servers with Ctrl+C.

## Verification

```sh
make test
make lint
cd frontend && npm run build
```

For the individual acceptance commands from the repository root:

```sh
source .venv/bin/activate
(cd backend && pytest)
(cd frontend && npm run build && npm run type-check)
```

Tests migrate a temporary SQLite database. The sample filing is at
`datasets/reports/apple-10k.pdf`.

## Demo and uploads

Run `make seed-demo` from the root to apply migrations and index the
bundled filing in the shared demo session. Run `make run` and use a
second terminal to list it or upload a copy to a fresh session.

```sh
curl -fsS -H 'X-Session-Id: demo' http://localhost:8000/documents
session=$(python3 -c 'import uuid; print(uuid.uuid4())')
curl -fsS -H "X-Session-Id: $session" -F file=@datasets/reports/apple-10k.pdf \
  -F 'company=Apple Inc.' http://localhost:8000/documents
```

Keep the session identifier private. Configure MAX_UPLOAD_BYTES and
UPLOAD_DIR in the root .env. See the [Phase 2A contract](docs/api_contract.md#phase-2a--implemented-documents-api)
for status polling, downloads and deletion.
