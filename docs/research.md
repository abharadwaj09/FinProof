# Research and operational limits

In Library, choose **Inspect disclosures and compare reports** after
processing a filing. Select a figure and optionally a second filing.
Use **Inspect evidence** to read the sources and **Download evidence
report** to save the JSON locally. The export contains filing text.
Handle it with the same care as the original reports. Use the live API.

## What the evidence supports

- The server rechecks each selected cell against its PDF. On a linked
  note's opening page it looks for a USD scale, explicit year columns,
  optional group headings and an explicitly labelled total. It shows
  components only when exactly one breakdown sums to the reported
  amount in that year and scale. The test for Johnson & Johnson
  inventories follows Note 3 to PDF page 70. The component amounts
  2,337, 2,815 and 7,292 sum to 12,444. This is page-level support
  for a breakdown. It does not extend the cell audit to note components.
- When a revenue row has unique compatible gross profit and cost rows,
  the calculation engine and verifier check their sum against revenue,
  then divide gross profit by that sum. Expand the steps to inspect the
  calculation. This path does not implement arbitrary multi-hop questions.
- Differences require matching mapped monetary metrics, currency,
  statement, section, scope, reporting basis, restatement flag and
  period metadata including a known matching end date. Read both
  filings even when these match. A stored flag cannot establish the
  absence of a restatement.
- Search retrieves up to five passages from the first 5,000 overlapping
  text windows per report. BM25 uses literal words. A second score uses
  cosine similarity of sparse, curated financial concepts. Synonyms can
  retrieve related text without a literal match. No learned reranker is
  used. Search for terms such as litigation or restatements and inspect
  the PDF. Hits are context only. Legal interpretation, determining the
  effect of a disclosure, general nested tables and unrestricted
  text-and-table reasoning remain **BLOCKED** pending labelled examples
  and validation. No model generates financial answers in production.

## FinQA development retrieval

From the root, with the project virtual environment active, run

```sh
curl -fsSL https://raw.githubusercontent.com/czyssrs/FinQA/main/dataset/dev.json -o /tmp/finqa-dev.json
PYTHONPATH=backend python evaluation/finqa_retrieval.py /tmp/finqa-dev.json > /tmp/retrieval.json
diff -u evaluation/finqa-dev-retrieval.json /tmp/retrieval.json
```

The script checks SHA-256 before reading the [FinQA](https://github.com/czyssrs/FinQA)
development data. Each candidate is a sentence or a table row with its
header. Ranking uses the question and those candidates. Scoring compares
IDs with gold_inds after ranking. The original overlap calculation counted
synonyms in the numerator but unique concepts in the denominator. It
retrieved 1,148 of 1,513 gold IDs and complete evidence for 619 of 883
questions. Using unique concepts throughout retrieved **1,151 of 1,513**
gold IDs and complete evidence for **620 of 883** questions. This is a
development rerun on supplied text and tables, with different chunking
from PDF search. [Every missing ID](../evaluation/finqa-dev-retrieval.json)
is recorded. FinQA answer accuracy remains **BLOCKED** until a separate
end-to-end QA adapter is validated. The benchmark does not measure PDF
extraction, independent unseen filings or superiority to LLM baselines.

## Local OCR

Install OCRmyPDF, Tesseract with English language data and Ghostscript
locally. Run only on trusted files in an isolated environment.

```sh
python scripts/ocr_report.py scan.pdf searchable.pdf
```

The command requires a new output path and skips pages with text.
Check the copy against the original before uploading it. OCR can change
digits, minus signs, years and cell boundaries. A synthetic scan converted
successfully. Financial accuracy on scans is unmeasured. Direct upload
of image-only reports remains unsupported.

## Remaining external checks

- **BLOCKED** Independent filing results require new documents and
  independently verified, frozen questions. The requested Coca-Cola
  and Caterpillar reports were absent. No prior results were replaced.
- **BLOCKED** Live LLM parser and conventional RAG comparisons require
  configured provider access. The existing evaluation-only A/B adapters
  were left alone. No provider was called.
- **BLOCKED** A comprehensive security review, production stress tests,
  hosted provider login, distributed failover and alert delivery need a
  controlled deployment and independent checks. See [operations](deployment.md#optional-services).
