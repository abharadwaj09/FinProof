# FinProof AI

An AI financial analyst that answers questions about annual reports, computes reproducible calculations, and shows the exact page and figure behind every number.

Phase 7 adds the [Benchmark Lab](docs/benchmark.md) to the Apple demo.
FinProof connects Library, Analyst and Statements to the extraction, question and
verification APIs. Parsing is rule-based by default. Provider adapters
have been tested with mocks. See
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

Local development defaults to SQLite in `backend/finproof.db` and local
PDF storage. For hosted PostgreSQL and private object storage, follow
[Supabase setup and verification](docs/supabase.md). Inject credentials
only into the backend host environment.

## Development

```sh
make run
```

This applies migrations and starts Uvicorn on port 8000 and Next.js on
port 3000. Open /library or /design on the frontend. In another terminal
check the API with `curl -fsS http://localhost:8000/health`. Expect
`{"status":"ok"}`. Stop both servers with Ctrl+C.

## Follow a figure to the filing

Open [Library](http://localhost:3000/library) and choose **Load the Apple
demo**. This uploads the bundled report into your browser session. Once
ready, choose **Open in Analyst** and ask “What were total assets in
FY2026?” Select the figure to open PDF page 37 (printed page 34). Use
the tabs below the PDF to inspect the raw text, calculation and checks.
On narrow screens, select a figure to open the evidence panel. Pan
within the PDF or change the zoom to read the rest of the row.

The browser keeps a random session ID and selected report in local
storage and per-report conversation history in tab session storage.
Treat the session as private. The API takes the ID in a request header.
The public demo PDF and matching PDF.js module and worker are copied
into frontend/public before development and production builds.
Only the bundled example is public. Uploaded documents use the API.

Configure `CORS_ORIGINS` in the backend environment as an explicit
comma-separated list, for example `https://app.example.com`. For Next,
export `NEXT_PUBLIC_API_URL` before startup or build, or set it in
`frontend/.env.local`. It defaults to `http://127.0.0.1:8000`.
A deployed frontend needs a separately hosted API.

### Recorded mode

For an offline walkthrough, run from the repository root.

```sh
cd frontend
NEXT_PUBLIC_MOCK=1 npm run dev -- -p 3001
```

Open [the recorded Library](http://localhost:3001/library) and load
the demo. This mode serves the Apple PDF and replays the questions
in docs/apple_questions.json and docs/apple_followups.json. Statements
uses the recorded facts and calculations in docs/apple_statements.json. Use
suggested questions and period options. Arbitrary uploads and questions
require live mode. Mock mode defaults to off. Pairing it with a non-local
API URL stops startup and build.

### Browser and coordinate tests

Run these commands in frontend/ after setup. The schema generator uses
the repo virtual environment. Playwright uses /usr/bin/chromium when
available. Otherwise install Chromium with `npx playwright install chromium`.

```sh
npm run generate
npm test
npm run lint
npm run type-check
npm run build
```

With `make run` active on the default ports, run `npm run e2e` from
frontend/ in a separate terminal. Use a development database because
the tests register demo documents in fresh browser sessions. With the
recorded server on port 3001, run `NEXT_PUBLIC_MOCK=1 npm run e2e`.
Live tests save [screenshots](docs/screenshots/) and exercise the
protected PDF route and actual file uploads. Both modes compare the
highlight with independently rendered PDF.js text spans at three zoom
levels. The viewer uses the unrotated crop-relative top-left point,
the PDF.js page view box and user unit, then the viewport transform.
Only the canvas backing buffer scales with device pixel ratio.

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
