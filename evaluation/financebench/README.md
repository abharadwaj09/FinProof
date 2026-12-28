# FinanceBench external evaluation for FinProof

**Status:** Phase 23B baseline preparation  
**FinProof application baseline:** `1cc29fcbfdcd1fae6cf91ade9a84c4bde7500e83`  
**Upstream dataset revision:** `cc39aeb4afdf33909ee1412188bf89035950c2eb`  
**Purpose:** Evaluate FinProof on externally authored financial questions and source filings without tuning against the evaluation set.

## What this sample contains

The pinned Patronus AI sample contains:

- 150 annotated questions.
- 84 unique source documents.
- 32 companies.
- 50 metrics-generated, 50 domain-relevant and 50 novel-generated questions.
- 189 evidence-page annotations.
- 112 10-K, 15 10-Q, 9 8-K and 14 earnings-document question associations.

The 150 questions are all marked `OPEN_SOURCE`. The source repository describes the sample as open-source, but its GitHub repository metadata has no declared license and no LICENSE file was present at the pinned revision. **Do not commit or redistribute the raw JSONL files or downloaded PDFs in FinProof.** Confirm usage/redistribution rights with the dataset authors before packaging or sharing them. This project stores only the adapter, protocol, checksums and aggregate results.

Citation: Islam et al., *FinanceBench: A New Benchmark for Financial Question Answering* (2023), [arXiv:2311.11944](https://arxiv.org/abs/2311.11944). Cite the authors and upstream repository in any report or presentation.

## Important schema observation

The upstream README documents an evidence field named `evidence_doc_name` and metadata field `comany_sector_gics`. In the pinned JSONL records inspected for this adapter, the actual fields are `evidence.doc_name` and `gics_sector`. The adapter accepts the documented evidence alias when present, but validates the actual pinned schema and checks that each evidence document matches the question's `doc_name`. The metadata file has 361 rows and one duplicate name for a document not referenced by the 150 questions; unused duplicate metadata is ignored, while conflicting metadata for a question-referenced document is rejected.

Evidence page numbers are **zero-indexed physical PDF page indices**, not printed page numbers. Never compare them directly to a one-indexed page label without converting.

## Acquisition (keep files local and ignored)

From the repository root, create the private local data folder:

```powershell
New-Item -ItemType Directory -Force evaluation/financebench/private_data | Out-Null
$base = "https://raw.githubusercontent.com/patronus-ai/financebench/cc39aeb4afdf33909ee1412188bf89035950c2eb/data"
Invoke-WebRequest "$base/financebench_open_source.jsonl" -OutFile "evaluation/financebench/private_data/financebench_open_source.jsonl"
Invoke-WebRequest "$base/financebench_document_information.jsonl" -OutFile "evaluation/financebench/private_data/financebench_document_information.jsonl"
```

Download the source PDFs listed in the document-information file into:

`evaluation/financebench/private_data/pdfs/<doc_name>.pdf`

Use the source links provided by the dataset authors. Keep a record of the final URL, retrieval date, HTTP status, PDF SHA-256 and PDF page count. Check each file begins with the PDF signature and do not accept HTML error pages as PDFs. Respect source-site rate limits and terms. Do not upload the benchmark PDFs to a shared or production FinProof account.

The sample references 84 distinct documents. Some links may be redirects or investor-relations landing pages; review those individually rather than blindly trusting the URL. The adapter's preparation step does not download or execute anything from those links.

## Step 1 — Validate and freeze the input manifest

```powershell
python -m evaluation.financebench.prepare
```

Default inputs are the two JSONL files under `private_data/`. The script validates row counts, unique IDs, question categories, company/document joins, evidence pages and schema fields. It computes SHA-256 hashes and writes a create-only manifest under the ignored `results/` directory.

The deterministic issuer-disjoint split is computed by SHA-256 of a fixed seed and normalized company name. The split is recorded in the manifest before running FinProof. It is a **public, pre-registered holdout**, not a secret dataset; it must not be described as a blind or private benchmark.

## Step 2 — Required evaluation protocol

The initial baseline must run against the unchanged FinProof application code at `1cc29fcb`, with:

The runner enforces this exact match by default. Its integrity check compares the committed `backend/app` tree with the pinned baseline commit, verifies that the baseline commit is available, and rejects uncommitted backend changes. This strict default protects the original baseline protocol.

For a deliberately post-baseline evaluation (for example, after PR #31 narrative-grounding changes), pass `--allow-backend-changes`. This does **not** weaken or rewrite the original baseline: the sealed artifact records `evaluation_mode=post_baseline_candidate` and a SHA-256 hash of the backend source diff. Use a separate create-only output path and report these results as post-baseline/post-tuning, never as the original baseline.

Example:

```powershell
python -m evaluation.financebench.run --allow-backend-changes --output evaluation/financebench/results/post-pr31-held-out-predictions.json
```

- `LLM_PROVIDER=none`.
- Dense retrieval and reranking disabled.
- A disposable SQLite database and local file storage.
- One isolated session per benchmark document.
- The actual source PDF uploaded through the normal `POST /documents` route.
- Questions sent through the normal `POST /ask` route.
- No gold answer, justification, evidence text or evidence page supplied to FinProof.
- Predictions sealed to a new, create-only result file before grading.
- No production endpoints, production credentials or production data.

All 150 questions should be retained in the manifest. The final run is complete only if every required source PDF is present, passes integrity checks and every question receives a recorded prediction or explicit execution error. A partial run must be labelled partial and must not be compared as the full 150-question score.

## Scoring — keep task types separate

FinanceBench answers are not all simple numbers. In the pinned sample, all 50 metrics-generated gold answers are numeric-only. Domain-relevant and novel-generated answers often contain narrative explanations, multiple figures or qualitative conclusions.

Report separate metrics:

1. **Metrics-generated numeric score:** exact/declared-tolerance numeric match, unit match and answer coverage.
   Grading policy `strict-units-sign-v2` distinguishes days, years, ratios, percentage points, per-share amounts and total currency. Contradictory result metadata and non-finite values are unscorable; ambiguous gold units require manual review. Relative tolerance remains 1% (or 0.05 percentage points for percentages/pp), but both values must have the same sign, with zero matching only zero. Historic frozen reports retain their original scoring policy; do not compare scores across policies without an explicitly labeled regrade of the same sealed predictions.
   The supplemental ratio-unit diagnostic covers only questions explicitly asking for a ratio when the gold answer is a bare numeric value. The diagnostic interprets the omitted dimensionless unit without changing the value; stated units, percentages, changes and ambiguous targets are excluded. Refusals remain in its candidate denominator. The supplemental ratio diagnostic does not alter strict published-gold metrics or failure classes.
2. **Domain-relevant and novel-generated:** numeric-only answers may be automatically graded; narrative answers require a documented human rubric/review. Do not use string similarity as a substitute for correctness.
3. **Citation page precision and recall:** compare returned `pdf_page_index` values to the annotated zero-indexed evidence page set. Report citation bounding-box presence separately. Page agreement alone does not prove cell-level precision.
4. **Verification safety:** count verified answers unsupported by annotated evidence, wrong-period/wrong-unit answers and incorrect refusals.
5. **Coverage and refusal:** answerable questions refused, correct abstentions, and errors.
6. **Latency and resources:** ingestion time, query p50/p95, peak RSS and API usage.

FinanceBench evidence annotations are references for offline scoring only. They are never model context. The annotated evidence may not exhaust every valid supporting page, so label page recall as agreement with the provided annotations, not absolute evidence recall.

Publish denominators, category breakdowns, missing-document counts, error counts and examples of misses. Preserve raw predictions and the first-pass report unmodified. If any tuning uses this public sample, label subsequent runs post-tuning and do not present them as independent held-out results.

## Limitations and caveats

- The sample is public and may have appeared in other model evaluations.
- It is not a hidden test set.
- It is primarily public-company filings and does not by itself establish legal-document QA coverage.
- Some questions require analyst judgment or qualitative interpretation.
- Evidence page annotations are zero-indexed and may not be exhaustive.
- No performance result should be claimed until the full PDF-backed run has been executed and manually reviewed.

## Reproduction

The preparation utility is:

```powershell
python -m evaluation.financebench.prepare --questions <path> --documents <path> --output <new-output-dir>
```

The output directory is create-only to protect first-pass artifacts. The source PDFs and raw question data are intentionally excluded from Git.

## Upstream references

- [FinanceBench repository](https://github.com/patronus-ai/financebench)
- [FinanceBench paper](https://arxiv.org/abs/2311.11944)
- [Pinned question data](https://github.com/patronus-ai/financebench/blob/cc39aeb4afdf33909ee1412188bf89035950c2eb/data/financebench_open_source.jsonl)
- [Pinned document metadata](https://github.com/patronus-ai/financebench/blob/cc39aeb4afdf33909ee1412188bf89035950c2eb/data/financebench_document_information.jsonl)

### Input integrity gate

The download, runner and offline grader now recheck the frozen question-file
SHA-256 and exact question-ID partition. The runner verifies that the PDF
manifest belongs to the original question manifest, and copies each PDF into a
sealed temporary stream while rechecking the PDF signature, size and SHA-256.
Only the exact verified stream can reach the upload route. A missing or changed
file becomes an explicit recorded execution failure, not a substituted source.

The grader requires the original question and PDF manifests and checks their
hashes against the sealed predictions, then rejects missing, duplicated or
changed question metadata. Legacy sealed predictions without a redundant
question-file hash remain compatible only when their original frozen manifest
binds the same exact question bytes.

The first locally reproduced holdout comparison is documented in
[the aggregate report](../../docs/financebench-heldout-2026-12-28.md).

## Controlled Gemini comparison (post-baseline diagnostic)

The runner defaults to no API. Explicitly opt in to compare the **same frozen
split, PDFs, and committed backend** in three arms:

- `deterministic`: rules only, zero provider attempts.
- `api-assisted`: existing API-first eligible question parsing; deterministic
  formula and policy guards remain authoritative.
- `hybrid`: rules-first for complete local numeric plans; Gemini is available
  for eligible unresolved plans. Both live modes allow optional narrative
  retrieval-term expansion, not LLM-generated financial answers.

The actual question and catalog metadata (metric names, periods, operations)
can be sent to Gemini. No annotated answers, filing text, or extracted numeric
facts are supplied to the parser. The comparison is not a new blind holdout.
Keep production routing and the original submission unchanged.

In a trusted Bash terminal, use an existing, authorized Gemini key. Do not
paste it into chat, commit it, or put it into a command-line argument. Choose
a Gemini model enabled for the project; the runner does not assume any model
is available for free. A dedicated evaluation project/credential and no other
concurrent traffic on its quota are recommended.

```bash
export LLM_PROVIDER=gemini
read -rp 'Gemini model ID: ' LLM_MODEL
export LLM_MODEL
read -rsp 'Gemini API key: ' LLM_API_KEY; echo
export LLM_API_KEY
export LLM_MIN_INTERVAL_SECONDS=6.1
set -e
D=evaluation/financebench/results
python -m evaluation.financebench.run --allow-backend-changes --mode deterministic --output "$D/paired-deterministic.json"
python -m evaluation.financebench.run --allow-backend-changes --mode api-assisted --max-api-calls 40 --output "$D/paired-api-assisted.json"
sleep 61
python -m evaluation.financebench.run --allow-backend-changes --mode hybrid --max-api-calls 40 --output "$D/paired-hybrid.json"
unset LLM_API_KEY
python -m evaluation.financebench.compare --deterministic "$D/paired-deterministic.json" --api-assisted "$D/paired-api-assisted.json" --hybrid "$D/paired-hybrid.json" --manifest "$D/baseline-manifest.json" --pdf-manifest "$D/held-out-pdf-manifest.json" --questions evaluation/financebench/private_data/financebench_open_source.jsonl --output "$D/paired-comparison.json"
```

Use a new output prefix for each attempt. Run the live arms serially and wait at
least 61 seconds between independent processes; within one isolated evaluation
process, the runner enforces at least 6.1 seconds between every outbound
generation attempt, including 429 retries (at most 10 RPM). The call cap is 40
per live arm by default. This is a process-local limit, not a shared-project
quota guarantee: avoid any other Gemini usage on that quota while testing.
If an arm exhausts its budget or gets no nonempty provider content, its
predictions are sealed but the CLI exits nonzero and comparison rejects it.
HTTP failures, retries and missing token metadata are visible in the aggregate.
Token totals are observed response counts, not billed cost; narrative answers
must be independently reviewed and strict numerical failures among verified
responses must be investigated before changing any production default.
