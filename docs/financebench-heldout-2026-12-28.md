# FinanceBench — first locally reproduced held-out comparison (2026-12-28)

This is an aggregate report, not a distribution of FinanceBench raw data, PDFs,
questions, answers, evidence annotations or raw predictions. The data source is
Patronus AI FinanceBench, pinned upstream commit
`cc39aeb4afdf33909ee1412188bf89035950c2eb` (Islam et al., 2023,
[paper](https://arxiv.org/abs/2311.11944)).

## Protocol and integrity

- Validated 150 questions, 84 source documents, 32 companies and 189 evidence
  annotations. The frozen issuer-disjoint partition contains 122 development
  and 28 held-out questions across 19 source filings.
- All 19 holdout PDFs passed signature, page-count and evidence-page checks.
  Five primary links failed or returned HTML; the downloader recorded fallback
  to the same named PDF in the pinned upstream repository.
- The unchanged historical application `1cc29fcbfdcd1fae6cf91ade9a84c4bde7500e83`
  ran in a detached worktree. The evaluation adapter was copied in without
  changing the historical backend. The candidate
  `5bc3e03ef35e0fd094398d664c443e267496ff55` was evaluated separately in
  post-baseline mode.
- Both runs used the actual upload and ask routes, disposable local SQLite and
  local storage, a separate session per document, no model provider, no dense
  retrieval or reranking. All predictions were sealed before offline grading.
  Both runs used the same local Python 3.12 environment and dependency set
  (PyMuPDF 1.28.2, FastAPI 0.169.1, SQLAlchemy 2.0.59).
- PDF files were rehashed against the download manifest before grading.
  The initial runner did not enforce hashes at upload time; the new integrity
  gate remedies that limitation for future runs. The new grader checked both
  sealed artifacts against the frozen manifests before scoring.

| Local artifact | SHA-256 |
| --- | --- |
| Pinned question JSONL | `a5a2aa673e573e55675fc3c0f9aa38c1cf59d2abc91edb077534f71f10a71877` |
| Pinned document-information JSONL | `1c69127783879de8cdadb159d2181f39bc3123b8e0ebf74031c3969d69189575` |
| Frozen manifest | `f778ef178966fea27d48037eca47ab0a522741e42dce4e10e58356ec1dba8e1f` |
| Download manifest | `c82cda2dfca18627eb0e4d5528d7246baea3f8a6862c2f3fb91a43b52e58f80b` |
| Original sealed predictions | `9456235d7d27476bd82fb86f4a7f5e8a7b96fa728a7981416023b5bbf40081e3` |
| Post-PR40 sealed predictions | `32eef02a4b039eaaf8776622aea2cd9bc18d356e7aa467af24ae580848314286` |
| Candidate backend source diff | `4f3360e4e1ef8eae9d427437cc7a341ce70490036822eedf1cc439b3b4aae671` |

These are hashes of the exact local artifacts, not hashes of independently
redistributed files. Generated manifests include timestamps/paths. Raw
artifacts remain local, ignored and create-only.

## Results — 28-question public holdout

| Measure | Historical baseline | Post-PR40 candidate |
| --- | ---: | ---: |
| PDF ingestion ready | 19/19 | 19/19 |
| Execution errors | 1/28 | 0/28 |
| Answer coverage (not accuracy) | 1/28 | 6/28 |
| Refusals | 26/28 | 22/28 |
| Numeric questions answered | 0/18 | 6/18 |
| Raw gold exact with units/currency | 0/18 | 1/18 |
| Raw gold within tolerance with units/currency | 0/18 | 1/18 |
| Explicit question-scale-aware within tolerance, with units/currency | 0/18 | 3/18 |
| Magnitude-only tolerance with units/currency | 0/18 | 4/18 |
| Sign agreement among magnitude matches | N/A | 3/4 |
| Unit/currency agreement among numeric answers | N/A | 5/6 |
| Micro citation-page precision | 0/2 | 6/6 |
| Micro citation-page recall vs annotations | 0/37 | 6/37 |
| Queries with all annotated pages | 0/28 | 6/28 |
| Bounding boxes present | 2/2 | 9/9 |
| Ingestion p50 / p95 (ms) | 5721.49 / 14778.69 | 5431.52 / 10297.58 |
| Query p50 / p95 (ms) | 57.95 / 319.16 | 72.94 / 218.92 |
| Peak RSS (MiB) | 225.67 | 218.13 |

The 18 numeric questions are metrics-generated; the other 10 are five
domain-relevant and five novel-generated narrative questions. Narrative
correctness/grounding is **pending human verification**; the historical
baseline answered one narrative question and the candidate refused all ten.
All six candidate answers supplied matching annotated PDF pages, which is not
proof of cell-level correctness. The strict published-gold score remains low.
Question-scale-aware grading only applies the explicitly requested scale
when published gold omits it, and magnitude-only agreement is never counted
as a correct answer. Timing is an observed local run, not a controlled
performance benchmark.

The raw strict automated grading classified the candidate as one correct,
four wrong values, one wrong unit/currency, 12 numeric refusals and ten
narrative refusals. Some raw value mismatches have a different interpretation
under explicit question-scale-aware grading. The sign discrepancy and wrong
unit/value classifications require independent review. Do not relax source
or semantic verification to improve coverage.

The original public holdout is now observed. Use the separate development
partition for failure-driven improvements; future evaluations influenced by
these results must be labeled post-tuning, not an independent blind test.
The full 150-question evaluation, narrative human review, and broader legal
and OCR benchmarks remain incomplete.
