# FinProof HTTP contract

Only `GET /health` ships in Phase 1. The other routes below are proposals
for the four workspace views. Examples use fictional data. IDs are opaque
strings. Requests and responses use JSON unless specified. GET requests
have no body. Unknown IDs return 404 with `{"detail":"Document not found"}`
or equivalent resource detail.

## Fact

JSON Schema (2020-12). All keys are present. Values preserve source
precision as decimal strings. Multiply by scale for base units. A percent
value of "12.5" means 12.5 percentage points. Dates use ISO calendar dates.
For instant periods the start can be null. Page, row and column indexes
start at zero. Bounding boxes use [left, top, right, bottom] in PDF points
from the page's top left. Printed numbers are independent of PDF indexes.

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "additionalProperties": false,
  "required": [
    "fact_id", "document_id", "company", "metric_raw", "metric_normalized",
    "value", "raw_text", "scale", "currency", "fact_type", "period",
    "period_start_date", "period_end_date", "period_type", "scope",
    "reporting_basis", "restated", "pdf_page_index", "printed_page_number",
    "table_id", "row", "col", "bbox", "extraction_method", "extraction_confidence"
  ],
  "properties": {
    "fact_id": {"type":"string"},
    "document_id": {"type":"string"},
    "company": {"type":"string"},
    "statement": {"type":["string","null"]},
    "section": {"type":["string","null"]},
    "metric_raw": {"type":"string"},
    "metric_normalized": {"type":["string","null"]},
    "value": {"type":"string","pattern":"^-?[0-9]+([.][0-9]+)?$"},
    "raw_text": {"type":"string"},
    "scale": {"type":"integer","minimum":1},
    "currency": {"type":["string","null"]},
    "fact_type": {"enum":["monetary","percent","ratio","per_share","count"]},
    "period": {"type":"string"},
    "period_start_date": {"type":["string","null"],"format":"date"},
    "period_end_date": {"type":["string","null"],"format":"date"},
    "period_type": {"type":"string"},
    "scope": {"type":"string"},
    "reporting_basis": {"type":"string"},
    "restated": {"type":"boolean"},
    "pdf_page_index": {"type":"integer","minimum":0},
    "printed_page_number": {"type":["integer","null"]},
    "table_id": {"type":["string","null"]},
    "row": {"type":["integer","null"]},
    "col": {"type":["integer","null"]},
    "bbox": {"type":"array","items":{"type":"number"},"minItems":4,"maxItems":4},
    "extraction_method": {"type":"string"},
    "extraction_confidence": {"type":"number","minimum":0,"maximum":1}
  }
}
```

## Answer

All six fields are required. The response to POST /queries below is a full
example. Each operand references a fact and repeats the exact value and
scale. Each citation locates the supporting figure. Checks name a validation
and record whether it passed. A verified answer passes all required checks.
Use caveats for qualified answers and insufficient when evidence cannot
support an answer. Use a null formula for non-calculations and empty arrays
when evidence is absent.

```ts
type Answer = {
  answer: string
  formula: string | null
  operands: { fact_id: string, value: string, scale: number }[]
  citations: { fact_id: string, document_id: string, pdf_page_index: number,
               bbox: [number, number, number, number] }[]
  checks: { name: string, passed: boolean, detail: string }[]
  status: "verified" | "caveats" | "insufficient"
}
```

## Requests and successful responses

### GET /health

200 after a database round trip.

```json
{"status":"ok"}
```

### POST /documents

Multipart request with file part `file=@report.pdf` and text part
`company=Example`. Returns 201.

```json
{"document_id":"d1","filename":"report.pdf","company":"Example"}
```

### GET /documents

200

```json
[{"document_id":"d1","filename":"report.pdf","company":"Example"}]
```

### GET /documents/d1/file

200 with Content-Type application/pdf and binary body starting with `%PDF-`.
Open at the citation's page index and highlight its bbox.

### GET /documents/d1/facts?period=FY24

This early proposal is superseded by the grouped Phase 6 contract below.

200 with a list of facts for the statements view. Omit period for all facts.

```json
[{
  "fact_id":"f1","document_id":"d1","company":"Example",
  "metric_raw":"Net sales","metric_normalized":"revenue",
  "value":"42.10","raw_text":"42.10","scale":1000,"currency":"USD",
  "fact_type":"monetary","period":"FY24","period_start_date":"2024-01-01",
  "period_end_date":"2024-12-31","period_type":"duration","scope":"consolidated",
  "reporting_basis":"GAAP","restated":false,"pdf_page_index":13,
  "printed_page_number":12,"table_id":"income","row":0,"col":1,
  "bbox":[50,80,110,94],"extraction_method":"text","extraction_confidence":0.99
}]
```

### POST /queries

```json
{"document_ids":["d1"],"question":"What were FY24 sales in dollars?"}
```

200 with an Answer and response header `X-Trace-Id: q1`.

```json
{
  "answer":"FY24 sales were $42,100.",
  "formula":"f1.value * f1.scale",
  "operands":[{"fact_id":"f1","value":"42.10","scale":1000}],
  "citations":[{"fact_id":"f1","document_id":"d1","pdf_page_index":13,"bbox":[50,80,110,94]}],
  "checks":[{"name":"currency","passed":true,"detail":"Reported in USD"}],
  "status":"verified"
}
```

### GET /queries/q2

200 with the stored question and Answer. This example shows a trace for
a query that lacked evidence.

```json
{"trace_id":"q2","question":"What was FY25 revenue?","result":{"answer":"FY25 is missing.","formula":null,"operands":[],"citations":[],"checks":[{"name":"period","passed":false,"detail":"Only FY24 available"}],"status":"insufficient"}}
```

### POST /benchmarks

```json
{"document_ids":["d1","d2"],"metric_normalized":"revenue","period":"FY24"}
```

200 with aligned, base-unit figures.

```json
{"period":"FY24","currency":"USD","rows":[{"document_id":"d1","fact_id":"f1","value":"42100"},{"document_id":"d2","fact_id":"f2","value":"35800"}]}
```

## Phase 2A — implemented documents API

These operations supersede the Phase 1 proposals for upload and listing.
Use `/pdf` to read a stored file. The earlier `/file` proposal and the
fact and query routes are still proposals. The live specification is at
`/openapi.json` and interactive documentation at `/docs`.

Send `X-Session-Id` with every document request. Generate a random UUID
with `crypto.randomUUID()` and keep it in browser session storage. The
header accepts 1–128 letters, digits, underscores or hyphens. Treat it as
a bearer credential. Anyone with the identifier can access its documents.
The shared `demo` session is for public examples only.

### POST /documents

Send multipart field `file` and optionally `company` (up to 200 characters).
The default limit is 25 MiB per file (MAX_UPLOAD_BYTES=26214400). Enforce
a total request limit at the reverse proxy too, since multipart parsing
can spool temporary files before application validation. UPLOAD_DIR
defaults to ./uploads relative to the backend working directory.

```sh
curl -H "X-Session-Id: $session" -F file=@datasets/reports/apple-10k.pdf \
  -F 'company=Apple Inc.' http://localhost:8000/documents
```

202 example

```json
{"document_id":"d1","filename":"apple-10k.pdf","company":"Apple Inc.","page_count":123,"status":"queued"}
```

Each stored file has a generated UUID filename. The display name is
sanitized. A database index enforces uniqueness by session and SHA-256
of the original bytes. Blank documents are empty. Documents averaging
fewer than ten extractable alphanumeric characters per page are treated
as scans. There is no OCR fallback.

Errors have a stable code and a human-readable message. For example

```json
{"code":"scanned","message":"scanned PDFs are not supported yet"}
```

| HTTP | Code | Action |
| --- | --- | --- |
| 415 | not_pdf | Choose a file starting with the PDF signature. |
| 413 | too_large | Reduce the file size. |
| 422 | corrupted | Re-export the document as a valid PDF. |
| 422 | password_protected | Remove the password before uploading. |
| 422 | empty | Select a file with page content. |
| 422 | scanned | Supply a text-based PDF. |
| 422 | invalid_request | Check the session header and form fields. |
| 409 | duplicate | Use the existing document in this session. |
| 404 | not_found | Check the document ID and session. |

### GET /documents/d1/status

200 example

```json
{"stage":"processing","progress":1,"error":null}
```

Poll until ready or failed. Queued starts at 0. Processing runs in the
API process after the response and records progress every ten pages.
Ready means the page text is indexed at 100%. Fact extraction comes later.
Failed includes a message and the last progress value. If shutdown
interrupts a job, delete and upload it again.

### GET /documents

200 example for the same session after indexing

```json
[{"document_id":"d1","filename":"apple-10k.pdf","company":"Apple Inc.","page_count":123,"status":"ready"}]
```

### GET /documents/d1/pdf

200 with inline application/pdf bytes. A request with `Range: bytes=0-4`
returns 206 and the bytes `%PDF-`. Unknown and other-session IDs both
return 404 for PDF, status and delete requests.

### DELETE /documents/d1

204 with no body. Removes the stored PDF, indexed text, facts, related
fact links and associated query traces. The same bytes can be uploaded again.

## Phase 2B — statement extraction

Status can now be `extracting` after `processing` and before `ready`.
A ready document has finished the statement scan. This may yield no
facts when statements or fiscal headers are absent. Unmapped rows have
a null metric_normalized. A year-only header has a null period_end_date.
See [extraction and audit instructions](extraction.md).

## POST /calculate

Send the document owner's `X-Session-Id` header and a JSON body. For example,
the following program ran against the seeded Apple document.

```json
{
  "document_id": "69470472-ce4b-412b-b068-9fcab38745b7",
  "program": "margin(cb5a7324-68fe-571d-95b1-8af406a2fc4c,02a82d94-4793-5a85-aeb4-cd5c9b1bfbdc)"
}
```

Use IDs from your own extraction. See [three complete requests and
responses](apple_calculations.json), including operands, citations and all
seven checks. The first response includes these fields.

```json
{
  "answer": "33.01% (percentage)",
  "result": {
    "value": "33.00997840587761103012735102352799",
    "result_type": "percent",
    "unit": "%",
    "representation": "percentage"
  },
  "status": "verified",
  "error": null
}
```

The calculation response uses the answer fields above. Formula echoes
the program. Operands and citations appear once per available fact in
first-use order. Each operand also provides its raw value, metric labels,
period, currency, fact type, statement and section. Citations include the
nullable printed page. This endpoint uses the explicit statuses
`verified`, `verified_with_caveats` and `insufficient_evidence`.
The additional result has a decimal string, type, unit and representation.
See [calculation rules](data_contract.md) for the grammar and units.

A well-formed program returns HTTP 200 with checks even if verification
fails. Hard failures set result to null. An interpreter failure also sets
error, for example
`{"code":"division_by_zero","message":"The denominator is zero."}`.
Missing and out-of-document IDs both yield `unknown_fact`. A missing or
foreign document returns 404, an unfinished document returns 409 and
an invalid request or program returns 422. These HTTP errors use the
existing code and message envelope. The live schema is at `/openapi.json`.

## POST /ask

Pass the owning browser's `X-Session-Id` header and JSON. Use your own
document ID. These example IDs belong to one local demo run.

```json
{
  "document_id": "69470472-ce4b-412b-b068-9fcab38745b7",
  "question": "What was net income in FY2026?"
}
```

See [five recorded Apple requests and responses](apple_questions.json)
for all answer fields, operands, citations, checks and trace IDs.
The first answer was “Net income for FY2026 was USD 132,175 million.”
The result carries the base-unit amount as a decimal string. Lookups have
a null formula and check existence, PDF text, units, period and scope.
Calculations use the seven checks in [the data contract](data_contract.md).

Each response includes the calculation status, a unique `trace_id`,
`cache_hit`, nullable `clarification` and a strict `parsed` object.

```json
{
  "intent": "lookup",
  "metrics": ["net_income"],
  "periods": ["FY2026"],
  "operation": "lookup",
  "entity": null,
  "needs_clarification": false,
  "reason": null
}
```

- Questions must contain 1–500 characters before cleaning and remain
  nonempty after removing controls and trimming whitespace. A blank or
  oversized question returns 422. A missing or foreign document returns
  404. A document still awaiting extraction returns 409.
- Missing or ambiguous evidence, advice and predictions return HTTP 200
  with `insufficient_evidence` and a null result. For example, “profit
  FY2026” asks which profit the user means. The annual parser requires an
  explicit year or “latest”, “most recent” or “this year”. The latter
  phrases select the filing's newest fiscal period and disclose it.
- Net income comes from the income statement by default. Request the
  cash flow statement explicitly for the reconciliation line. A remaining
  duplicate requires clarification. Growth and annual differences use
  later then earlier, CAGR uses earlier then later, and two-metric ratios
  and differences follow mention order.

### Parser configuration and tracing

Without `LLM_API_KEY`, rules run locally and the trace records
`no_api_key`. For optional remote parsing, supply `LLM_PROVIDER` (openai
or gemini), `LLM_MODEL` and `LLM_API_KEY` through environment secrets.
One HTTP request uses a four-second timeout per network operation and
no retries. The provider receives only the question, available canonical
metric names, fiscal periods and operations, plus fixed schema instructions.
Invalid JSON, unknown names, extra fields, conflicting interpretations
and provider failures fall back to rules. Only application code resolves
fact IDs and builds programs.

The per-process cache holds up to 256 plans. Keys include the session
hash, document ID and SHA-256, taxonomy and parser versions, configuration,
normalized question and resolution metadata. Every hit rechecks evidence.
Each accepted question writes a QueryTrace, including refusals and cache
hits. It records parser, provider, fallback when applicable, token counts
when available, parsed fields, program, status and latency in milliseconds.

## GET /facts/{fact_id}

Use the same session header with a citation's fact ID. For example,
`GET /facts/5fc6f9ee-a910-567c-babf-df80640a0fa1` returns the demo net
income cell. The additive `footnotes` list contains each detected marker,
a zero-based `pdf_page_index` and a verbatim excerpt of up to 260 characters.
Unresolved markers have null page and excerpt. No markers gives an empty list.
Selected fields from the response follow.

```json
{
  "metric_normalized": "net_income",
  "period": "FY2026",
  "raw_text": "132,175",
  "value": "132175",
  "scale": 1000000,
  "currency": "USD",
  "pdf_page_index": 34,
  "printed_page_number": 32
}
```

The full response also includes the bounding box, document and fact IDs,
statement, section, scope, period dates, reporting basis, restatement flag,
table coordinates and extraction metadata. Missing and foreign IDs both
return 404. Both endpoints appear in the generated `/openapi.json`.

## Phase 6 statements

Both routes require X-Session-Id. A missing or foreign document returns
404. A document still being processed returns 409. Invalid inputs return
422. See [the Apple recording](apple_statements.json) for complete examples
of the two responses under `data` and `results`.

### GET /documents/{document_id}/facts

Example request for a single row and period

```http
GET /documents/d1/facts?statement=income&metric=net_income&period=FY2026&mapped_only=true
```

All filters are optional and combine by intersection. Use income, balance
or cash_flow for statement and a normalized name for metric. Unmapped
rows retain their printed label by default. The 200 response includes
these fields (abbreviated example).

```json
{
  "periods": ["FY2026"],
  "statements": [{
    "statement": "income",
    "sections": [{
      "name": null,
      "rows": [{
        "label": "Net income", "metric": "net_income",
        "cells": [{"fact_id": "F1", "period": "FY2026", "value": "132175",
          "scale": 1000000, "raw_text": "132,175", "display": "132,175",
          "usd_millions": "132175", "verified": true}],
        "change_program": null, "unavailable": "Not presented"
      }]
    }]
  }],
  "margins": {}
}
```

Rows follow filing order. Each cell includes operand fields, PDF page
index, printed page, bbox and lookup checks. Only verified USD monetary
cells have a USD millions chart value. Periods are newest first across
the document unless a period is requested. An absent cell means
“Not presented”. Keep a printed dash visible. For the newest two years,
a zero base or negative-to-positive change gives “n/a”. Ambiguous or
unmapped pairs give “Insufficient evidence”. Send available change and
operating margin programs to the batch route.

### POST /calculate/batch

```json
{"document_id":"d1","programs":["percent_change(F1,F2)","bad()"]}
```

The response is a 200 array of /calculate answers in request order
(abbreviated below). Each parsed program has its own verification
results. A parse error has no checks and leaves other entries intact.

```json
[
  {"formula":"percent_change(F1,F2)","answer":"18.00% (percentage)","status":"verified"},
  {"formula":"bad()","status":"insufficient_evidence","checks":[],"error":{"code":"unknown_operation"}}
]
```

Send 1 to 100 programs with at most 900 distinct fact IDs per request.
The existing CALCULATION_MAX_DEPTH limit applies to each program.
Verification reuses page reads only within the current request.

## Phase 7 Benchmark Lab

Both endpoints require X-Session-Id. Responses cover only the bundled
Apple filing and are shared across sessions. Neither endpoint reads
the caller's uploads. These routes are separate from the proposed
cross-document comparison route.

### GET /benchmark/results

Returns 200 and the most recent completed JSON file per system, summarized.
An empty directory yields `[]`. Each entry has system, parser, model,
retrieval, timestamp, git_commit, key_hash, pdf_hash, metrics, categories
and misses. See [the full recorded response](apple_benchmark.json).

### POST /benchmark/run

Send an empty JSON object with Content-Type application/json.

```http
POST /benchmark/run
Content-Type: application/json
X-Session-Id: example

{}
```

The server synchronously starts a fixed local Apple run with credentials
disabled. It returns 200 in the same format as GET. It preserves earlier
CLI-only results. Unknown body fields return 422. Concurrent requests
and new starts within 60 seconds of the last start return 429, for example

```json
{"code":"rate_limit","message":"Wait one minute before running the demo again."}
```

A failed worker or a timeout after 120 seconds returns 503. The lock
and cooldown apply per API process. Use a shared limiter before deploying
multiple workers. Running requires a Git checkout with a writable
evaluation/results directory and the backend Python environment.

## Research and account history

Use the same session header as for documents. In optional account mode
send an Authorization bearer access token. The server derives the owner
from the verified issuer and subject and replaces any client session ID.

`POST /research` accepts one or two selections from the facts endpoint.
The optional query searches the filing text (maximum 180 characters).

```json
{"selections":[{"document_id":"document-id","fact_id":"fact-id"}],"query":"contingencies"}
```

The response contains `reports` in selection order, `difference` (first
minus second in base units, otherwise null) and `caution` (reason for
withholding the difference, otherwise null). Each report contains
company, filename, cell, notes, passages, steps, restated and year_end.
Passages have zero-based pdf_page_index and text. Notes extend the
footnote schema with optional breakdown entries containing path and
raw_text. Steps include label, answer, inputs and citations. See the
generated Findings schema for all fields. An inaccessible filing or
unknown cell returns 404. A pending or unverifiable cell returns 409.
The rate limit is 30 requests per minute per IP.

`GET /documents/{document_id}/history` returns up to 50 saved question,
answer and saved (UTC timestamp) records, newest first. Only account
owners have saved answer snapshots. The shared demo returns `[]`.
An inaccessible document returns 404. Saved sentences describe prior
answers and do not trigger fresh verification.
