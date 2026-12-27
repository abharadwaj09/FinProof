# FinProof AI

<img width="1919" height="864" alt="image" src="https://github.com/user-attachments/assets/d7a79b53-1113-4ed4-ac54-1830a05dda0e" />


FinProof answers questions about annual reports, computes results from extracted
figures and links each figure to its place in the PDF.

[Live app](https://finproof-one.vercel.app) · [Production API (Render)](https://finproof.onrender.com/health) · [Parallel API (Azure UAE North)](https://finproof-backend.greenpebble-206bceae.uaenorth.azurecontainerapps.io/health) · [Deploy](docs/deployment.md) · [Azure Container Apps](deploy/azure/README.md) · [Run locally](#local-setup)

**[Phase 22L Fresh Frozen Evaluation](evaluation/phase22l/report.md)** — **15/16 (93.8%) numerical**, **19/20 (95.0%) overall**, **18/18 citations**, **4/4 expected refusals**, **0/20 incorrectly verified** on two previously unused official 2026 SEC EDGAR `ARS` filings (Pfizer + ExxonMobil, untouched before first execution, `LLM_PROVIDER=none`). See the full multi-filing matrix below (including preserved first-pass failures and the separate FinQA `159/1,127` frozen test result).

Earlier single-filing [Apple benchmark](docs/benchmark.md): 22 of 24 numerical on the pre-registered v2 set (frozen before implementation, written and seen by the developer). The v1 results were tuned on v1. LLM baselines A and B were not run. Parsing defaults to rules (`LLM_PROVIDER=none`). Provider adapters have been tested with mocks and an optional free-tier Gemini adapter (`gemini-3.5-flash-lite`, disabled by default).

## Filing support and limits

See [Research and operational limits](docs/research.md) for the disclosure
viewer, comparison rules, FinQA retrieval audit and local OCR conversion.
The [PS-05 gap-closure roadmap](docs/ps05-gap-closure-roadmap.md) distinguishes
implemented capabilities from partial and blocked areas and defines the
evaluation-led improvement sequence. The external FinanceBench evaluation
is being prepared; no results are claimed yet.
[Optional services](docs/deployment.md#optional-services) cover accounts,
saved answers, recoverable processing, shared limits and health checks.

Upload a complete annual report with selectable text. Scanned and
image-only PDFs are unsupported. A searchable PDF can still have
unreadable tables. If no statement figures were indexed, try a different
text-based export.

The Apple sample is a FY2026 Form 10-K. Development filings were
Microsoft and Walmart FY2025. The FY2024 test filings were
JPMorgan Chase, ExxonMobil and Johnson & Johnson. J&J rose from 2/10
to 10/10 after fixes for wrapped titles, split labels and fiscal columns.
**J&J is no longer held-out.** The three-filing result rose from 24/32
to 32/32 on the same questions. See the [original misses](evaluation/multi_company/report.md)
and [before and after results](docs/benchmark.md#extraction-follow-up-on-the-frozen-filings).

The parser targets English annual statements with identifiable issuers,
USD thousands, millions and billions, per-share values, share counts and
percentages. A separate Infosys FY2025 stretch run covered selected
consolidated INR crore amounts. There is no currency conversion or lakh
support. Check the source and units. Accuracy on untested filings is
unknown. See the [assumption audit](docs/filing-audit.md).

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

Open [Library](http://localhost:3000/library) and choose **Try the Apple sample**. This selects the read-only seed when available. Local development can also upload the bundled filing into your session. Once
ready, choose **Open in Ask** and ask “What were total assets in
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

Configure `ALLOWED_ORIGINS` in the backend environment as an explicit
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
bundled filing as a shared read-only demo. Run `make run` and use a
second terminal to list it or upload a copy to a fresh session.

```sh
session=$(python3 -c 'import uuid; print(uuid.uuid4())')
curl -fsS -H "X-Session-Id: $session" http://localhost:8000/documents/demo
curl -fsS -H "X-Session-Id: $session" -F file=@datasets/reports/apple-10k.pdf \
  -F 'company=Apple Inc.' http://localhost:8000/documents
```

Keep the session identifier private. Configure MAX_UPLOAD_BYTES and
UPLOAD_DIR in the root .env. See the [Phase 2A contract](docs/api_contract.md#phase-2a--implemented-documents-api)
for status polling, downloads and deletion.

## PS05 feature mapping

| Capability | Where to see it | Evidence and limits |
| --- | --- | --- |
| Server-executed Python | In Ask, expand **Show server-executed Python** and select **Download Python calculation**. | The backend generates the Decimal program from the verified calculation tree, executes that exact source in a restricted two-second Python process, and returns the exact source and stdout. A numeric answer is verified only when the Python Decimal output exactly matches the independent calculation engine in addition to the existing PDF, unit, period, scope and recomputation checks. Unsupported operations, refusals and replay failures withhold the result. |
| Filing analysis | Upload a selectable-text report in Library, then open Ask or Statements. | [Extraction](docs/extraction.md) and [filing support](#filing-support-and-limits) |
| Reproducible calculation | In Ask, select **Show server-executed Python** under an answered question. | The displayed/downloaded source is the exact deterministic backend template that ran. It is cross-checked against the calculation engine; see the [restricted replay contract](docs/server-python-replay.md). This is not arbitrary model- or user-authored code. |
| Source inspection | Select an operand to open its highlighted cell, then open a footnote in Evidence. | [Limited footnote links](docs/footnotes-audit.md) resolved 91 of 92 detected references across four filings. Ten inspected links matched. Note-only questions remain unsupported. |
| Linked disclosures and calculations | In Library, select **Inspect disclosures and compare reports**. | [Research](docs/research.md) reconciles supported note totals and shows a verified revenue-to-margin calculation when compatible inputs exist. |
| Cross-document analysis | Compare selected cells, inspect sources and export JSON. | Differences require compatible periods, scope, currency and accounting metadata. |
| Text retrieval | Search filing text alongside figures. | FinQA development retrieval found complete evidence for 620 of 883 questions in the top five. [Method and misses](docs/research.md#finqa-development-retrieval). The [separate FinQA test adapter](docs/finqa.md) matched 159 of 1,127 numerical targets on supplied text and tables, including 6 of 103 outside development and local tickers. This does not measure uploaded PDF performance. |
| Citation precision | Open Benchmark Lab and select a recorded Apple question set. | Matching printed-page citations divided by all returned page citations for answers without errors. Repeated pages count per operand. Refusals are excluded. No citations yields n/a. |
| Cell precision | Benchmark Lab, recorded runs and multi-company replay | Correct numerical answers only. Lookup cells checked directly. Calculation operand cells verified and result recomputed. |

**Cell precision on replay** counts one check per originally correct
numerical answer. Lookups require a matching value in the cited box after
scale conversion. For calculations the criterion is *operand cells verified and result recomputed*.
Full FinProof passed 25 of 25 on Apple v1 (tuned on v1), 22 of 22 on
Apple v2 and 40 of 40 across the other filings. The eight new J&J answers
passed separately. The old J&J run had only correct refusals.
These conditional counts do not measure overall accuracy or establish
that the right row and period were chosen.

Run `PYTHONPATH=.:backend:evaluation/multi_company python evaluation/cell_audit.py`
with Poppler installed. The [audit files](evaluation/cells) record misses
by ID (null means pass) and changes as before/after pairs. Poppler reads
word centres inside replayed boxes. Apple C reconstructs the plan and
checks its evidence against C's output. D uses returned citations.
The Apple archives saved pages and evidence text without boxes. The other
filings saved no citations, so historical box comparisons are unavailable.
See [benchmark methods and limits](docs/benchmark.md).

## Phase 22 multi-filing evaluation matrix

All runs below used `LLM_PROVIDER=none` (zero live AI API calls, deterministic Decimal engine, independent citation/bounding-box replay). First-pass failures are preserved unchanged alongside post-tuning replays.

| Suite | Protocol | Commit | Numerical | Refusals | Overall | Incorrectly verified | Citations |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| **Phase 22L · Pfizer + ExxonMobil** | **Fresh frozen, untouched** | `dd069e8` | **15/16 (93.8%)** | **4/4** | **19/20 (95.0%)** | **0/20** | **18/18** |
| Phase 22H baseline · Pfizer + ExxonMobil | Frozen baseline | `0ca2e80` | 11/16 (68.8%) | 4/4 | 15/20 (75.0%) | 0/20 | 14/14 |
| Phase 22K · Cisco + Mastercard | First pass (preserved) | `d8ebbf7` tree | 9/16 (56.3%) | 4/4 | 13/20 (65.0%) | 1/20 | 12/14 |
| Phase 22K · Cisco + Mastercard | Post-tuning (22L) | `ace865e` tree | 14/16 (87.5%) | 4/4 | 18/20 (90.0%) | 0/20 | 19/19 |
| Phase 22J · J&J + Visa | Post-tuning (22L) | `dd069e8` | 15/15 | 3/3 | 18/18 | 0/18 | 19/19 |
| Phase 22G · PepsiCo + Intel + Spotify (IFRS) | First pass (preserved) | `1dd862d` | 6/18 | 4/4 | 10/22 | 0/22 | — |
| Phase 22G · PepsiCo + Intel + Spotify (IFRS) | Post-tuning (22L) | `dd069e8` | 18/18 | 4/4 | 22/22 | 0/22 | 37/37 |
| Phase 22G · Adversarial safety | Safety replay (22L) | `dd069e8` | — | 17/17 | 17/17 | 0 critical | — |
| Phase 22C · P&G + Home Depot + Unilever (IFRS) | First pass (preserved) | `9b347a8` | 0/22 | 6/6 | 6/28 | 0/28 | — |
| Phase 22C · P&G + Home Depot + Unilever (IFRS) | Post-tuning (22L) | `dd069e8` | 22/22 | 6/6 | 28/28 | 0/28 | 43/43 |
| Phase 22E · NIKE | Sanity replay (22L) | `dd069e8` | 7/7 | 3/3 | 10/10 | 0/10 | 13/13 |
| Phase 19B · KO + CAT + NVS | Dev replay (22L) | `dd069e8` | 29/29 | 5/5 | 34/34 | 0/34 | 54/54 |
| **FinQA** (separate public benchmark) | Frozen test split | preserved | **159/1,127** | — | — | — | — |

**Honest limitations:** Zero observed incorrectly verified answers across these developer-authored datasets is not a universal guarantee of zero hallucinations on arbitrary filings. The untouched Pfizer/ExxonMobil frozen set covers 2 US GAAP SEC `ARS` filings (IFRS coverage is in Phase 22C Unilever and Phase 22G Spotify). Docling (`928 MB` RSS, `24.81 s/p` CPU) and the experimental logistic-regression classifier (`0.211` recall) are excluded from production; default deployment runs lightweight PyMuPDF (`~179 MB` full-stack RSS) with `LLM_PROVIDER=none`, `ENABLE_DENSE_RETRIEVAL=false`, and `ENABLE_RERANKER=false`.
