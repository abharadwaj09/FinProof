# Phase 23 — Stability, Generalization & Document Intelligence

**Status:** Planning baseline  
**Base commit:** `1828b5edf553221d9e5c063f89751707b0cef51a` (current `main` at plan creation)  
**Working branch:** `phase23-stability-generalization`  
**Production status:** No production changes are authorized by this plan.  
**Purpose:** Improve reliability and generalization without weakening FinProof's evidence-verification contract.

---

## 0. Baseline and guardrails

### Baseline captured

- Current `main`: `1828b5e` (PR #27, independent verified chart rendering).
- Latest inspected Test CI run: [51954418486](https://github.com/abharadwaj09/FinProof/actions/runs/51954418486).
- In that run, backend-and-eval, Windows compatibility, and frontend jobs passed. The frontend job includes unit tests, lint, type-check and production build.
- Playwright E2E: **6 passed, 39 failed** (45 total). The log includes outdated copy/selector assertions, but also assertions involving charts, answer text, loading states and workspace behavior. Each failure must be classified individually; do not assume all failures are harmless selector drift.
- Prior reported backend suite: 328 passed. Re-run on the pinned base before using it as the Phase 23 baseline.
- Current PR list was empty when inspected.

### Non-negotiable safety rules

1. Preserve `1828b5e` as the frozen submitted snapshot. Do not amend or rewrite it.
2. Do all work on Phase 23 branches. Never commit directly to `main`.
3. No production deployment, Vercel environment change, Render change, Azure revision update, Supabase mutation or secret rotation without explicit approval.
4. No database migration unless a separately reviewed requirement proves it necessary.
5. Never weaken tests by deleting assertions, broadening timeouts indiscriminately, skipping specs or replacing meaningful assertions with mere page-load checks.
6. A candidate found by retrieval is not an answer. Only the existing independent verification path may mark a financial answer `verified`.
7. Missing, ambiguous or unverified values remain missing. Never substitute zero, silently normalize a conflicting unit, or force a benchmark answer.
8. Keep first-pass results, failed runs, manifests and source checksums immutable. Post-tuning results must be stored separately.
9. Do not train or fine-tune a financial LLM in this phase. First establish independent data, failure categories and measurable baselines.
10. Keep optional dense retrieval, reranking and OCR disabled in the production profile until each passes its own acceptance gate.

---

## 1. Workstream 23A — Reliability and production hardening (P0)

**Goal:** Make the existing product reliably testable and observable before adding new intelligence features.

### A.1 Playwright triage and repair

1. Re-run the complete E2E suite against the exact base commit `1828b5e` with the isolated SQLite test stack.
2. Save Playwright HTML report, traces, screenshots, browser console output and backend logs as CI artifacts on failure.
3. Build a failure ledger with: spec/test name, failing assertion, observed UI/API behavior, root cause, classification (`stale locator`, `product regression`, `fixture drift`, `environment/timing`, or `test isolation`), owner and fix.
4. For stale selectors, prefer accessible role/name/label locators or stable `data-testid` hooks. Update the selector only after confirming the intended behavior is present.
5. For real regressions, fix the product and add a focused regression test.
6. Cover upload → processing → ready, Ask, direct facts, multi-hop answers, refusal, citations/PDF highlight, Python export, Statements charts, Benchmark Lab, mobile navigation, report deletion and cross-session isolation.
7. Ensure every test uses isolated data and cleans up its own uploaded documents.

**Acceptance gate:** 45/45 E2E tests pass on the same isolated stack; no assertions are removed or weakened; frontend unit tests, lint, type-check, build, backend pytest, Ruff and Windows compatibility pass. Record total E2E duration and keep it below 15 minutes without hiding slow tests.

### A.2 CI consolidation

- Inventory all workflows and identify duplicate Ruff, pytest, npm and Playwright runs.
- Keep one authoritative required path for backend, frontend, Windows compatibility and browser E2E.
- Keep specialized PDF-location/evaluation integrity checks if they provide distinct coverage.
- Use concurrency cancellation for superseded branch runs where safe.
- Set explicit job timeouts and upload useful artifacts before a timeout.
- Do not remove a workflow until its coverage is mapped to a surviving job.

**Acceptance gate:** one documented CI matrix; no duplicate full-suite execution without a clear reason; every required job reports an actionable result.

### A.3 Health monitoring

- Inspect the existing health workflow and its `FINPROOF_HEALTH_ORIGIN` configuration.
- Make missing configuration visible as a failed/needs-configuration check, not a silently skipped scheduled monitor.
- Probe the public frontend, active backend `/health`, backend `/health/ready`, and a non-mutating database readiness check.
- Monitor Render and Azure independently; distinguish expected Azure scale-to-zero cold starts from real outages.
- Avoid logging session identifiers, authorization headers, database URLs, API keys or document contents.
- Use bounded retries and report cold/warm latency separately.

**Acceptance gate:** scheduled checks run successfully with configured origins; alerts are actionable; no secrets or private document data appear in logs.

### A.4 Resource and endpoint protection

Audit `backend/app/security.py`, router dependencies and all expensive routes. The initial review flagged `/calculate` and `/calculate/batch` as possible gaps; confirm against current code before changing anything.

- Apply consistent authentication/session ownership and bounded rate limits to calculation routes.
- Add request-size, batch-size, calculation-depth, concurrency and execution-time budgets.
- Review disclosure indexing and ingestion for CPU, memory, page-count and storage limits.
- Ensure limits return stable structured errors and do not leak whether another user's document exists.
- Test concurrent requests, boundary values, invalid sessions and cross-session access.

**Acceptance gate:** targeted security tests pass; existing legitimate flows remain functional; resource-heavy requests are bounded; no verification bypass is introduced.

### A.5 Dependency reproducibility

- Inventory backend/frontend runtime and development dependencies.
- Identify unpinned direct dependencies and transitive dependency drift.
- Add a reproducible lock/constraints mechanism compatible with current deployment and Windows CI.
- Generate a dependency-change report and run the full suite before adopting updates.
- Avoid broad upgrades during the same change as security or behavior fixes.

**Acceptance gate:** clean installs reproduce passing tests on Linux and Windows; deployment images build from the lock/constraints file.

---

## 2. Workstream 23B — Independent benchmark expansion (P0/P1)

**Goal:** Measure generalization on externally authored questions and reports, not just developer-created challenge sets.

### Dataset plan

1. Inspect the official FinanceBench repository, dataset license, attribution requirements and redistribution terms before downloading or committing data.
2. Start with the publicly available 150-question sample only if its terms permit the intended use. Otherwise store retrieval scripts and a documented manual acquisition process, not restricted data.
3. Keep FinanceBench separate from FinQA and all internal PDF challenge suites.
4. Record for every example: question ID, issuer, filing accession/source URL, document checksum, fiscal period, accounting basis, expected answer, unit/currency, expected evidence page/section and annotation provenance.
5. Split by issuer/document into development and held-out test sets. Do not let the same filing or near-duplicate question templates leak across splits.
6. Freeze the test manifest and checksums before running the candidate. Preserve the first run unchanged.
7. Have financial ground truth reviewed independently where feasible. Flag uncertain labels rather than forcing a gold answer.

### Required metrics

- Numerical exact-match accuracy and tolerance-based accuracy, with tolerances declared before evaluation.
- Answer coverage (fraction answered).
- Accuracy among answered questions.
- Overall success (correct answers plus correct refusals).
- Over-refusal rate on answerable questions.
- Incorrectly verified / unsupported answer rate.
- Refusal precision and recall on unanswerable questions.
- Citation precision, page accuracy and bounding-box replay accuracy.
- Evidence recall.
- p50/p95 latency, ingestion time, peak RSS and token/API usage if applicable.
- Per-issuer, US GAAP/IFRS, statement/note, direct/multi-hop and unfamiliar-label breakdowns.

**Acceptance gate:** reproducible command and frozen manifest; no tuning against held-out results; report failures and refusals separately; no claim of universal accuracy from a small sample.

---

## 3. Workstream 23C — Selective OCR and document understanding (P1, isolated experiment)

**Goal:** Recover answerable facts from scanned, image-based or badly encoded PDF pages without making OCR guesses look verified.

### Design

1. Keep the existing PyMuPDF text/layout path as the fast default.
2. Add a page-quality detector using raw extracted text (before cleanup), replacement/control-character rates, text density, image coverage, font anomalies and table/statement cues.
3. Route only suspicious pages to OCR. Do not OCR every page by default.
4. Preserve the original PDF checksum, physical page index, printed page number when explicitly detected, original page coordinate system and source bounding boxes.
5. Store OCR provenance: engine/version, language-data checksum, render DPI, page checksum, confidence/quality indicators and resource-limit outcome.
6. Validate row label, column/year header, numeric value, currency, scale, sign/parentheses, percent marker, statement scope and table context before an OCR-derived operand can enter a calculation.
7. Ambiguous digits, decimal points, currency symbols or units must remain unverified. Do not autocorrect OCR to match expected answers.
8. Treat two OCR passes from the same model as a consistency check, not independent proof. Evaluate an independent engine if feasible.
9. Bound pages, pixels, DPI, CPU time, concurrency, cache size and memory. Cache by PDF checksum + page + engine/model version + settings, using atomic writes.
10. Prototype on an isolated branch and local/adequately sized test environment. Do not add heavyweight Docling to the production image without fresh memory/latency evidence.

### Evaluation corpus

Use a small, frozen set containing:
- native text PDFs (control group),
- image-only scans,
- broken font mappings,
- rotated/skewed pages,
- multi-line financial tables,
- repeated headers and continued tables,
- mixed currency/scale notes,
- footnote references and negative/parenthesized values.

**Acceptance gate:** OCR must improve answerable evidence recall while preserving or improving citation/bbox precision; no increase in incorrectly verified answers on adversarial tests; stay within declared resource budgets. Report OCR ingestion latency separately from query latency.

---

## 4. Workstream 23D — Retrieval optimization (P1, isolated ablation)

**Goal:** Improve retrieval recall for unfamiliar financial labels without increasing false positives.

Compare on identical frozen documents/questions:

- Existing lexical/BM25 baseline.
- Existing hybrid retrieval.
- Reciprocal Rank Fusion (RRF) of lexical and dense rankings.
- Optional cross-encoder reranking with a strict top-k and time budget.
- Existing accounting semantic guards enabled and disabled only as a diagnostic ablation, never as a production relaxation.

Measure:
- candidate Recall@1/5/10,
- precision@k and nDCG where labels exist,
- end-to-end numerical accuracy and coverage,
- over-refusal and incorrectly verified rate,
- semantic hard-negative false positives,
- p50/p95 latency, model load time, peak RSS and cost.

Use the same candidate evidence and independent verifier for every configuration. Dense similarity is not accounting equivalence. Preserve guards for gross/net, adjusted/reported, segment/consolidated, current/non-current, cash/non-cash, provision/settlement and trade/broader receivables.

**Acceptance gate:** adopt a retrieval change only if it improves held-out end-to-end results with no regression in incorrectly verified answers, citation precision or refusal safety, and fits the target hosting budget. Keep the default sparse path if gains are not demonstrated.

---

## 5. Workstream 23E — Official financial fact reconciliation (P2, research)

**Goal:** Add independent corroboration, not silently replace PDF evidence.

- Prototype SEC EDGAR company facts/XBRL for eligible US issuers.
- Map issuer identity, CIK, accession, taxonomy concept, unit, context start/end, instant vs duration, dimensions/segments and filing date.
- Compare PDF-extracted facts with matching XBRL facts only when issuer, period, scope, unit, currency and accounting context agree.
- Handle amended filings/restatements and distinguish original from later-reported values.
- Preserve both sources and show discrepancies explicitly.
- Never treat a matching XBRL value as proof that the PDF citation points to the correct cell.
- Respect SEC fair-access/rate policies and cache responsibly.

**Acceptance gate:** reconciliation is an optional evidence panel with provenance and discrepancy status. It cannot silently change the verified answer or bypass PDF-cell verification.

---

## 6. Execution order and branch strategy

Use separate branches from the frozen baseline:

1. `phase23-stability-generalization` — this plan and coordination only.
2. `phase23a-e2e-reliability` — CI/E2E, monitoring, rate limits and resource bounds.
3. `phase23b-financebench` — benchmark adapter, manifests and reports; no core behavior changes initially.
4. `phase23c-selective-ocr` — isolated OCR prototype and corpus.
5. `phase23d-retrieval-ablation` — RRF/reranker experiments.
6. `phase23e-xbrl-reconciliation` — independent reconciliation prototype.

Do not combine OCR, retrieval and parser changes in one branch. Each experiment must be independently attributable and reversible. Merge only after its acceptance gate and a full regression replay. Production rollout requires a separate approval.

### Suggested first execution sequence

**First:** 23A.1 — capture and classify all 39 Playwright failures. This is the immediate blocker to trustworthy regression testing.

**Second:** 23B — freeze and run the external benchmark baseline before tuning extraction/retrieval.

**Third:** 23C and 23D as isolated experiments, prioritizing the failure categories exposed by 23B.

**Fourth:** 23E only after the PDF evidence pipeline and benchmark protocol are stable.

---

## 7. Required deliverables for every workstream

Each branch must include:

- A short problem statement and hypothesis.
- Exact base commit and changed-file list.
- Frozen dataset/document manifest and checksums (where applicable).
- Reproduction commands and environment versions.
- First-pass results preserved unmodified.
- Before/after metrics with failures and over-refusals shown.
- Unit, integration, adversarial and regression tests.
- Resource measurements (latency, memory, CPU and API usage).
- Security/privacy review for changed endpoints or data flows.
- Explicit GO / CONDITIONAL GO / NO-GO recommendation.
- Rollback instructions.

**Phase 23 completion means measured improvement with preserved safety—not merely more features or a green build.**
