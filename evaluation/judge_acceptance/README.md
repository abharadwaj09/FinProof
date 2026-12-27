# Independent judge-acceptance evaluation

**Purpose:** Independently test whether FinProof's public product can answer ordinary financial-document questions reliably across unfamiliar issuers and document layouts.

This is an evaluation protocol, not a claimed result. No questions, gold answers, evidence annotations or scores are included yet. An independent reviewer must author and seal the test set.

## Independence and freeze

1. Select a reviewer who did not implement FinProof's parser, retrieval, extraction or calculation changes and who has not seen the target questions in development.
2. Before authoring questions, record the exact FinProof commit SHA, backend configuration, frontend build SHA, enabled retrieval/provider flags and the PDF-processing environment.
3. Freeze the implementation for the run. Do not tune on these questions, source PDFs, gold answers or evidence annotations.
4. The reviewer keeps the gold answer/evidence file separate from the application runtime. The application receives only the PDF upload and question.
5. Hash every source PDF and the sealed question file. Preserve the first prediction artifact and do not overwrite it.
6. If a defect is fixed after the run, report a separate post-tuning replay. Do not relabel it as the independent first pass.

## Test-set requirements

Create **30–50 questions** across at least **three issuers not used in the development/frozen filing suites**. Use complete, publicly available filings with different layouts, not three copies of the same template.

Include a balanced mixture of:

- Direct financial lookups with period and unit qualifiers.
- Two-period comparisons and percentage changes.
- Multi-hop calculations with operands across statements.
- Table + footnote questions.
- Narrative/accounting-policy questions.
- Combined numerical + explanatory questions.
- Questions with missing, ambiguous, wrong-issuer or unsupported evidence that should be refused.

At least two distinct table-layout challenges must be represented (for example, multi-level headers, wrapped row labels, side-by-side periods, merged cells, or a schedule continued on another page). Record the layout type for each relevant question.

Do not use FinanceBench or FinQA questions as the only source of this test set. Public benchmark questions are not secret or blind. The reviewer should create fresh questions from the selected filings and preserve the source pages independently.

## Per-question annotation

Use `question.schema.json` for the sealed annotation. Each answerable question should include:

- The exact question as submitted.
- A normalized gold answer and acceptable numerical tolerance, if any.
- Expected currency, scale, unit and fiscal period.
- Required fact/table-cell/narrative evidence with zero-indexed PDF page indices.
- Row/column or source-box annotation when cell-level evidence is available.
- Expected formula or reasoning description for numerical multi-hop cases.
- Whether the correct outcome is an answer or an abstention, and why.

Gold annotations are for offline grading only. Never send them to FinProof.

## Execution protocol

1. Use a disposable SQLite database and local document storage.
2. Upload each PDF through the ordinary `POST /documents` endpoint.
3. Wait for processing to complete and record ingestion latency and extraction status.
4. Submit each question through the ordinary `POST /ask` endpoint with no gold context.
5. Save the complete raw response, citations, checks, formula, operands, refusal reason and latency in a create-only prediction file.
6. Seal/hash predictions before the independent reviewer runs the grader.
7. Grade numerical, narrative, citation and refusal outcomes separately. Human-review narrative claims and cell-level evidence.
8. Preserve provider/runtime errors and missing documents. Do not silently drop failures or score a partial run as complete.

## Required report

Publish counts and denominators, both overall and per issuer/category:

| Measure | Definition |
| --- | --- |
| Numeric correctness | Correct answer under the pre-registered tolerance divided by answerable numeric questions |
| Unit/period correctness | Correct unit, scale, currency and fiscal period |
| Operand selection | Required evidence leaves selected correctly |
| Citation page agreement | Returned source pages matching reviewer annotations |
| Cell citation accuracy | Correct source cell and box overlap/containment, where annotated |
| Narrative support | Human-reviewed claims supported by the cited passage and its qualifiers |
| Unsupported verified answers | Answers marked verified without sufficient gold evidence |
| Abstention precision | Correct refusals divided by all refusals |
| Coverage | Answered answerable questions divided by answerable questions |
| Latency | Ingestion and Ask p50/p95; include hardware/runtime context |
| Operational failures | Upload, parsing, timeout, API and internal errors |

Do not collapse these measures into a single score. Report wrong verified answers prominently, with examples and evidence. A zero count on a small sample is an observation, not a guarantee.

## Privacy and reproducibility

Keep source PDFs and sealed gold annotations outside the public repository unless redistribution rights are explicit. Store only the protocol, hashes, aggregate results and reviewer-approved excerpts in Git. Use a disposable environment; never upload evaluator PDFs into the production user account.

## Completion gate

The independent evaluation is complete only when all 30–50 questions have a prediction or explicit execution error, all source PDFs pass hash/page-count checks, the sealed gold file is unchanged, and the report contains per-issuer and per-category denominators plus a human-reviewed narrative/citation sheet.
