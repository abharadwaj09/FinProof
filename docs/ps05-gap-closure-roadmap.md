# PS-05 gap-closure roadmap

**Repository:** FinProof  
**Baseline:** `1cc29fcbfdcd1fae6cf91ade9a84c4bde7500e83`  
**Status:** Planned engineering work; no production behavior is changed by this document.

## Objective

Close the remaining gaps in PS-05 — *Hallucination-Resistant Tabular + Text Financial/Legal QA* — by extending FinProof's existing extraction, evidence and deterministic verification architecture. Do not replace the trusted Decimal calculation engine with free-form model arithmetic, and do not claim support until it is measured on frozen examples.

## Current capability assessment

| PS-05 capability | Current implementation | Accurate status |
| --- | --- | --- |
| Financial PDF ingestion | Upload validation, page text indexing and PyMuPDF extraction | Implemented for supported text-based PDFs |
| Physical table preservation | Detected table cells, raw text, table/row/column IDs and PDF bounding boxes | Implemented for supported annual financial statements |
| Multi-level/nested/cross-page tables | Physical grids and selected table extensions; general hierarchy and continuation graph not established | Partial |
| Footnotes and disclosures | Disclosure indexing, numeric note-table cells, fact-to-disclosure links and selected footnote references | Partial |
| Numerical reasoning | Restricted typed calculation grammar, Decimal evaluator, intermediate steps and independent verifier | Implemented within supported grammar and fact-resolution limits |
| Arbitrary multi-hop question planning | Rules/templates and constrained planners for supported families | Partial; not unrestricted decomposition |
| Text + table reasoning | BM25 and curated financial-concept retrieval, narrative claim extraction and selected combined flows | Partial; general free-form cross-source reasoning remains blocked |
| Python calculation output | Reproducible downloadable Decimal calculation templates; server executes the restricted calculation engine | Implemented as inspectable output, not arbitrary Python execution |
| Citation traceability | Source page, cell bounding box, operands and PDF highlighting; selected disclosure citations | Implemented for supported evidence types |
| Legal document QA | Grounded disclosure excerpts and legal-advice refusal guards | Partial; legal interpretation and general clause/obligation reasoning are not implemented |
| Scanned PDF support | Local OCR preprocessing script; direct image-only uploads are rejected | Experimental/partial; financial OCR accuracy is unmeasured |
| Independent evaluation | Frozen project-authored sets, multi-company replay, FinQA adapter and new FinanceBench adapter preparation | Partial; broader external evaluation is next |

## Non-negotiable design principles

1. **Evidence before generation.** Models and planners may propose a query plan, but facts and narrative claims must resolve to source evidence.
2. **Typed evidence.** Keep financial facts, note-table cells, narrative passages, legal clauses and derived calculation steps distinguishable.
3. **Independent verification.** Re-open source PDFs, verify coordinates/text, check units and periods, and recompute numerical operations independently.
4. **Abstention is a valid outcome.** Missing, ambiguous, conflicting or unsupported evidence must not be converted into a plausible answer.
5. **No arbitrary code execution.** Keep the restricted Decimal calculation language authoritative. Generated Python remains an inspectable, downloadable reproduction artifact unless a separately justified safe execution requirement is approved.
6. **No unsupported legal advice.** Legal-document support must remain descriptive and source-grounded. Do not predict outcomes, recommend action or present legal interpretations as fact.
7. **Frozen evaluation first.** Record a baseline before changing extraction, retrieval, parsing or verification behavior. Never tune against the held-out set and then report it as independent.

## Implementation sequence

### Phase 23B — External financial evaluation

**Purpose:** Establish what the current application can answer on externally authored questions and filings.

Work:
- Validate and hash the pinned FinanceBench sample and metadata.
- Use an issuer-disjoint public holdout; disclose that it is public, not blind.
- Download only the required held-out PDFs initially, recording source URL, retrieval date, SHA-256 and page count.
- Upload each PDF through the real application routes using disposable SQLite/local storage.
- Ask questions without exposing gold answers, evidence text, or evidence pages to the application.
- Seal raw predictions before offline grading.
- Separate numeric-only automatic scoring from narrative human review.
- Report numeric correctness, unit correctness, citation-page agreement, unsupported verification, refusal/coverage, per-category and per-issuer results, and latency.
- Preserve all failures and provider/runtime errors.

**Exit criteria:** Complete reproducible held-out run, integrity manifest, raw predictions, automatic scoring report and a human-review sheet for narrative cases. A partial download or partial run must be labelled partial.

### Phase 23C — Unified text/table evidence graph

**Purpose:** Make it possible to reason across a financial figure, its footnote, and the narrative that qualifies it without flattening away provenance.

Proposed evidence node types:
- `financial_fact`: existing statement Fact with period, scope, unit and source box.
- `note_table_cell` / `note_table_row`: existing structured disclosure evidence.
- `narrative_passage`: paragraph or sentence span with page, bounding box and section.
- `derived_step`: a typed calculation step whose leaves point to evidence nodes.
- `legal_clause`: future bounded clause evidence type, only when a legal corpus is introduced.

Proposed relationship types, only where independently supported:
- `qualifies`: a note or paragraph qualifies a financial fact.
- `defines`: a passage defines a metric or accounting treatment.
- `continues_on`: a table continues across pages.
- `parent_of`: a header/group row scopes child rows.
- `supports`: a source span supports a claim or derived step.
- `contradicts`: independently extracted evidence conflicts with another source.

Implementation should first reuse and audit the existing `FactDisclosureLink`, `FactRelation`, `DisclosureItem` and `NarrativeClaim` models. Do not add a generic graph database or schema migration until a concrete relationship cannot be represented safely. Every edge needs source/target IDs, relation type, provenance and a validation rule. Do not infer a relationship solely from proximity or embedding similarity.

**Exit criteria:** Frozen tests covering at least: a statement amount qualified by a note, a note-table value linked to its parent metric, a narrative passage defining a metric, a conflicting disclosure, and a multi-source question. Each answer exposes the evidence nodes and relationship path. Invalid or ambiguous links cause abstention.

### Phase 23D — Table hierarchy and cross-page reconstruction

**Purpose:** Extend the existing physical cell grid to represent table semantics without damaging source geometry.

Work:
- Represent multi-level headers and header-to-column relationships.
- Identify row groups, indentation and parent/child labels.
- Detect continuation candidates using repeated headers, page adjacency, table geometry and matching captions.
- Preserve original per-page cell coordinates while linking logical tables across pages.
- Resolve footnote markers to note references and note-table cells.
- Maintain raw source cells separately from normalized semantic labels.
- Add confidence and explicit unresolved states; never silently merge ambiguous tables.

**Exit criteria:** Independently annotated PDF fixtures for multi-level headers, merged cells, continued tables, blank cells, nested note tables and footnote qualifiers. Measure cell detection precision/recall, header association accuracy, continuation accuracy and citation-box correctness. Keep existing annual-report extraction regression sets green.

### Phase 23E — Bounded legal and regulatory document QA

**Purpose:** Address the legal side of PS-05 without turning FinProof into a legal-advice system.

Start with source-grounded extraction of:
- Parties and named entities.
- Filing/case identifiers and dates.
- Clauses and section references.
- Obligations, conditions, exceptions and deadlines as quoted or closely summarized text.
- Litigation/regulatory events and stated status.
- Disclosed contingency amounts and their explicit qualifiers.
- Cross-references to schedules, exhibits and footnotes.

Use a separately labelled legal corpus and independent human annotations. Legal questions should return concise descriptive answers with exact clause/page/section citations. Keep legal advice, recommendations, predictions and definitive legal interpretations out of scope.

**Exit criteria:** Separate legal QA benchmark with clause-level citation annotations, qualifier/exception tests, cross-reference tests, adversarial prompt-injection tests and refusal tests. No legal capability claim until reviewers confirm every gold answer and citation.

### Phase 23F — Scanned PDF and OCR evaluation

**Purpose:** Determine whether OCR can be used without corrupting financially significant information.

Work:
- Keep OCR preprocessing separate from normal ingestion initially.
- Retain original PDF and OCR-derived searchable PDF/text as distinct artifacts.
- Capture OCR engine/version, language, page-level confidence and processing metadata.
- Flag low-confidence digits, decimal points, minus signs, parentheses, years, units and table boundaries.
- Require source-image verification for high-impact financial cells.
- Compare OCR output with human-labelled scanned-document fixtures.

**Exit criteria:** Measured numeric extraction precision, recall and sign/scale accuracy on a frozen scan set. Low-confidence or contradictory values must be withheld. Do not enable OCR as a silent default.

## Evaluation metrics by capability

| Capability | Required measures |
| --- | --- |
| Table extraction | Cell precision/recall, header association, row hierarchy, continuation detection, coordinate accuracy |
| Financial reasoning | Numeric exact/tolerance match, operand selection accuracy, unit/period/scope correctness, calculation verification |
| Narrative QA | Claim support rate, evidence completeness, contradiction handling, human-rated answer correctness |
| Legal/regulatory QA | Clause retrieval recall, qualifier preservation, citation correctness, safe abstention |
| Citation quality | Page precision/recall against annotations, box overlap/containment, source-text match |
| Hallucination resistance | Unsupported verified answers, wrong-entity answers, wrong-period answers, false confidence, over-refusal |
| Operations | Ingestion success, latency p50/p95, memory, deterministic replay and error rate |

Do not combine these into one accuracy score without publishing the individual denominators and category breakdowns.

## First implementation target

The immediate work is Phase 23B. The first engineering improvement should be selected from actual held-out failure analysis, not from assumptions. Expected failure categories are:
- extraction failure: source value or table cell was not captured;
- retrieval failure: relevant passage or cell was not retrieved;
- interpretation failure: wrong metric, period, entity or requested operation;
- planning failure: incomplete or invalid multi-hop dependency graph;
- verification failure: unsupported answer was accepted or valid answer was withheld;
- citation failure: answer was right but source location was wrong or incomplete.

Only after classifying errors should the corresponding subsystem be changed. Keep the original baseline result immutable and run the same frozen cases after each change.

## Explicit non-goals

- Rewriting the application as an unrestricted agent.
- Executing arbitrary LLM-generated Python.
- Claiming universal financial or legal accuracy from small developer-authored datasets.
- Treating page-level citation as proof of cell-level support.
- Enabling OCR or semantic retrieval without measured quality.
- Providing legal advice or predictions.
