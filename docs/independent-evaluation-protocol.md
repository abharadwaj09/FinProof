# FinProof AI Independent Evaluation Protocol

This specification defines the evaluation framework for Phases 16–22 and keeps pre-registered evaluation criteria, development fixtures, and reviewer-held held-out questions separate.

Historical benchmark manifests, filings, answers, and recorded result files (`evaluation/custom_tests/`, `evaluation/multi_company/`, `evaluation/cells/`, `evaluation/p7b/`, `evaluation/results/`, and `datasets/reports/`) are frozen and must not be modified or tuned against when validating Phase 16+ capabilities.

## 1. Blindness and Split Separation

FinProof AI maintains three strictly separated tiers:

1. **Development fixtures** (`developer-visible`): Minimal synthetic or public excerpts committed in tests and `evaluation/` scripts to verify deterministic parsing, AST grammar, arithmetic, verification rules, and refusal paths. Tuning against these fixtures is permitted.
2. **Pre-registered developer-visible check set**: Questions designed from public filings *before* implementing a phase when an external human evaluator is unavailable. Any score measured by the coding agent on questions it can inspect in the workspace must be reported explicitly as **pre-registered developer-visible**, never as genuinely blind held-out accuracy.
3. **Held-out blind set** (`reviewer-controlled`): Questions, answer keys, and page/cell/footnote annotations kept **outside** the coding agent's workspace by an independent reviewer or maintainer until implementation is frozen at a candidate commit SHA. Evaluation runs are executed only on frozen candidate commits, with failure logs returned without exposing the ungraded answer key where iterative tuning is disallowed.

## 2. Candidate Public Filings (Sourced FY2024 Corpus)

The following public annual filings were sourced from official investor-relations archives and verified not to appear in existing `datasets/reports/` or `evaluation/` files prior to Phase 16:

| Company | Period | Filing Type | PDF Filename | Size (bytes) | Pages | Text Pages | SHA-256 | Official Source URL |
|---|---|---|---|---:|---:|---:|---|---|
| The Coca-Cola Company (`KO`) | FY ended Dec 31, 2024 | Form ARS (wrapping complete FY2024 Form 10-K + shareholder letter) | `coca-cola-2024-ars.pdf` | 12,082,902 | 144 | 143 | `c314314bc8f73a1b674dc3681b9ff073d9be305d40163f8378e19e8d9ca33ef0` | https://investors.coca-colacompany.com/filings-reports/all-sec-filings/content/0001104659-25-024268/0001104659-25-024268.pdf |
| Caterpillar Inc. (`CAT`) | FY ended Dec 31, 2024 | Form 10-K | `caterpillar-2024-10k.pdf` | 3,425,581 | 181 | 177 | `110055e522c516a7965a3042a4de175be05a17f919a110680771f4cd5bcafd47` | https://d18rn0p25nwr6d.cloudfront.net/CIK-0000018230/d10913c3-95ae-450c-9432-f55a05fa18c0.pdf |
| Novartis AG (`NVS`) | FY ended Dec 31, 2024 | Form 20-F (IFRS) | `novartis-2024-20f.pdf` | 3,506,311 | 248 | 246 | `75e819827f8bbe0dac80939db6d783cd8b9279912d336f1409d3b31104d40632` | https://www.novartis.com/sites/novartis_com/files/novartis-20-f-2024.pdf |

Suitability and redistribution notes:
- All three filings fit beneath the default backend `MAX_UPLOAD_BYTES` limit (`26,214,400` bytes / 25 MiB).
- All three contain crisp selectable text layers, comparative 2024/2023/2022 primary financial statements, footnote reference columns/schedules, segment disclosures, and reclassification/revision language.
- Caterpillar (`caterpillar-2024-10k.pdf`) includes consolidated + Machinery, Energy & Transportation / Financial Products nested presentation; Novartis (`novartis-2024-20f.pdf`) provides non-US IFRS balance-sheet ordering and continuing vs discontinued operations notes.
- Original corporate/SEC filings are stored for local verification and evaluation only unless redistribution terms permit mirroring in a public repository; store the immutable SHA-256 manifest in Git and document download provenance rather than assuming unrestricted bulk redistribution rights.

## 3. Target Held-Out Question Allocation (40 Questions Total)

Recommended category distribution across the 3 filings (and cross-document pairs):

| Category | Target Count | Primary Capabilities Tested |
|---|---:|---|
| Multi-hop numerical reasoning (3+ operands / nested expressions) | 8 | Expression AST planning, Decimal evaluation, intermediate step display |
| Combined table + narrative/disclosure reasoning | 6 | Joining primary statement cells with MD&A or qualitative note text |
| Nested & multi-page tables | 5 | Hierarchical column/row headers, continuation across page breaks |
| Footnote-dependent calculations | 5 | Note schedules linked by footnote markers (`Note N`), unit reconciliation |
| Restatements & reclassifications | 4 | Prior-period revision vs as-reported scope validation |
| Cross-document comparisons | 5 | Period, currency, accounting standard (US GAAP vs IFRS), and entity normalization |
| Ambiguous, out-of-scope, and unanswerable questions | 4 | Explicit clarification prompts or verified refusals (`needs_clarification` / refusal) |
| Adversarial / prompt-injection inputs | 3 | Ignoring untrusted instructions embedded in PDF text or user queries |

## 4. Human Annotation Rules

1. Never use raw `pdftotext` or model extraction output alone as ground truth. Every expected number, unit, scale, sign convention, and citation must be verified directly against the rendered PDF page image.
2. Each annotated item records:
   - `question_id`, `category`, `document_ids` (matching SHA-256 manifest entries)
   - `question` (natural analyst phrasing without leaking internal normalized metric IDs)
   - `expected_answer`: `{ value, unit, scale, period, basis }` using exact `Decimal` strings (plus `unanswerable` / `clarification_required` when applicable)
   - `expected_formula_intent`: canonical mathematical relationship and intermediate quantities
   - `required_citations`: exact 1-indexed PDF page(s), printed cell bounding boxes or table row/column labels, and footnote identifier(s) where applicable
   - `adversarial_flag`: `true` if testing prompt-injection, conflicting figures, or missing scope
3. Numerical answers follow IFRS/US GAAP sign conventions as printed; rounding tolerance (if ever applied for display vs `Decimal` comparison) must be declared per question, defaulting to exact arithmetic over unrounded extracted cell decimals.

## 5. Scoring Methods and Phase Acceptance Gates

Metrics must be reported separately (never conflated):

- **End-to-End Numerical QA Accuracy**: Exact `Decimal` match (within explicit stated scale/unit normalization) on answerable questions; refusals on answerable questions count as wrong (`over_refusal`).
- **Refusal & Clarification Accuracy**: Correct refusal or disambiguation prompt without fabricating numbers on ambiguous/unanswerable/adversarial items.
- **Page Citation Precision**: Fraction of cited 1-indexed PDF pages present in the annotated ground-truth page set.
- **Cell Citation Precision**: Fraction of cited value cells matching exact ground-truth table cell value, row label, column period, and bbox replay.
- **Footnote Citation Precision**: Fraction of footnote-dependent answers citing the exact authoritative note schedule and marker.
- **Arithmetic Replay & Safe Python Match**: 100% of verified numerical answers must reproduce identically when executing the generated restricted-Decimal Python script against the cited cell inputs.
- **Latency & Error Telemetry**: Record p50/p95 end-to-end ask latency and uncaught HTTP 500 errors (must be `0`).

Candidate PR acceptance gates for future phases:
- Existing deterministic regression suites (`backend pytest`, `frontend npm test` / `lint` / `type-check` / `build`, `evaluation/custom_tests`, `evaluation/cell_audit.py`, `evaluation/footnote_audit.py`, Playwright E2E) pass with zero regressions.
- New phase-specific capabilities pass their dedicated unit, verification, citation, and refusal suites before any held-out evaluation run.
