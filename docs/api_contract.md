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
    "metric_raw": {"type":"string"},
    "metric_normalized": {"type":"string"},
    "value": {"type":"string","pattern":"^-?[0-9]+([.][0-9]+)?$"},
    "raw_text": {"type":"string"},
    "scale": {"type":"integer","minimum":1},
    "currency": {"type":["string","null"]},
    "fact_type": {"enum":["monetary","percent","ratio","per_share","count"]},
    "period": {"type":"string"},
    "period_start_date": {"type":["string","null"],"format":"date"},
    "period_end_date": {"type":"string","format":"date"},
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
