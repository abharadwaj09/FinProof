"""Lightweight extraction quality diagnostics and adaptive evidence retrieval (Phase 22I).

Zero ML dependencies; compatible with Render free-tier memory constraints.
Retrieval proposes grounded candidates only; independent verification still
controls whether any answer may receive verified status.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from .models import DisclosureItem, Fact
from .retrieval import retrieve_disclosures, tokenize

_STMT_HINT_RE = re.compile(
    r"\b(?:consolidated\s+)?(?:statem\s*ents?\s+of\s+(?:income|operations|earnings|cash\s+flows?|financial\s+position)|"
    r"balance\s+sheets?|income\s+statements?|cash\s+flow\s+statements?)\b",
    re.IGNORECASE,
)
_NOTE_SPLIT_RE = re.compile(
    r"^(?:note\s+)?([1-9]\d?(?:\.\d{1,2}){0,2})[.:]?\s*$", re.IGNORECASE
)
_GROSS_RE = re.compile(r"\bgross\b", re.IGNORECASE)
_NET_RE = re.compile(r"\bnet\b", re.IGNORECASE)
_ADJUSTED_RE = re.compile(
    r"\b(?:adjusted|non[- ]?gaap|underlying|core|pro[- ]?forma)\b", re.IGNORECASE
)
_SEGMENT_RE = re.compile(
    r"\b(?:segment|region|geography|division|north\s+america|emea|apac)\b",
    re.IGNORECASE,
)
_CONSOLIDATED_RE = re.compile(r"\bconsolidated\b|\btotal\b", re.IGNORECASE)
_NONCASH_RE = re.compile(
    r"\b(?:non[- ]?cash|rollforward|additions?\s+from\s+acquisitions?)\b", re.IGNORECASE
)
_CASH_CAPEX_RE = re.compile(
    r"\b(?:capital\s+expenditures?|capital\s+spending|capex|purchases?\s+of\s+property)\b",
    re.IGNORECASE,
)

DiagnosticOutcome = Literal[
    "candidate_found",
    "semantically_incompatible",
    "extraction_gap",
    "absent_from_source",
]


@dataclass
class ExtractionDiagnostics:
    missing_statements: list[str] = field(default_factory=list)
    unrecognized_statement_pages: list[int] = field(default_factory=list)
    facts_missing_metadata: int = 0
    ambiguous_table_rows: int = 0
    unresolved_labels: int = 0
    total_facts: int = 0
    total_disclosures: int = 0

    def as_dict(self) -> dict:
        return {
            "missing_statements": self.missing_statements,
            "unrecognized_statement_pages": self.unrecognized_statement_pages,
            "facts_missing_metadata": self.facts_missing_metadata,
            "ambiguous_table_rows": self.ambiguous_table_rows,
            "unresolved_labels": self.unresolved_labels,
            "total_facts": self.total_facts,
            "total_disclosures": self.total_disclosures,
        }


@dataclass
class AdaptiveCandidate:
    disclosure: DisclosureItem
    score: float
    compatible: bool
    rejection_reason: str | None = None


@dataclass
class AdaptiveRetrievalResult:
    outcome: DiagnosticOutcome
    candidates: list[AdaptiveCandidate] = field(default_factory=list)
    rejected: list[AdaptiveCandidate] = field(default_factory=list)
    reason: str = ""


def diagnose_extraction(
    facts: list[Fact],
    disclosures: list[DisclosureItem],
    pages: list[str] | None = None,
) -> ExtractionDiagnostics:
    """Compute lightweight extraction health metrics without altering verification."""
    present_stmts = {f.statement for f in facts if getattr(f, "statement", None)}
    expected_stmts = ("income", "balance", "cash_flow")
    missing = [s for s in expected_stmts if s not in present_stmts]

    fact_pages = {
        f.pdf_page_index
        for f in facts
        if getattr(f, "pdf_page_index", None) is not None
    }
    unrec_pages: list[int] = []
    if pages:
        for idx, text in enumerate(pages):
            if idx in fact_pages:
                continue
            head = text[:1200]
            if (
                _STMT_HINT_RE.search(head)
                and len(re.findall(r"\d{1,3}(?:,\d{3})+", text)) >= 5
            ):
                unrec_pages.append(idx)

    missing_meta = sum(
        1
        for f in facts
        if not getattr(f, "period", None)
        or not getattr(f, "currency", None)
        or getattr(f, "scale", None) is None
    )
    ambiguous_rows = sum(
        1
        for d in disclosures
        if d.evidence_type in {"note_table_row", "statement_row"}
        and (not d.row_label or d.numeric_value is None)
    )
    unresolved = sum(
        1
        for d in disclosures
        if d.evidence_type == "note_table_row" and d.metric_key is None
    )
    return ExtractionDiagnostics(
        missing_statements=missing,
        unrecognized_statement_pages=unrec_pages,
        facts_missing_metadata=missing_meta,
        ambiguous_table_rows=ambiguous_rows,
        unresolved_labels=unresolved,
        total_facts=len(facts),
        total_disclosures=len(disclosures),
    )


def semantic_compatibility_check(query: str, item: DisclosureItem) -> str | None:
    """Return a rejection reason if query and candidate disagree on accounting semantics."""
    label_ctx = " ".join(
        part
        for part in (
            item.row_label or "",
            item.subsection_title or "",
            item.note_title or "",
            (item.qualifiers or {}).get("row_path", "")
            if isinstance(item.qualifiers, dict)
            else "",
        )
        if part
    )
    q_gross = bool(_GROSS_RE.search(query))
    c_gross = bool(_GROSS_RE.search(label_ctx))
    q_net = bool(_NET_RE.search(query))
    c_net = bool(_NET_RE.search(label_ctx))
    if q_gross and c_net and not c_gross:
        return "gross_vs_net_mismatch"
    if q_net and c_gross and not c_net:
        return "net_vs_gross_mismatch"

    q_adj = bool(_ADJUSTED_RE.search(query))
    c_adj = bool(_ADJUSTED_RE.search(label_ctx))
    if q_adj != c_adj and (q_adj or c_adj):
        return "adjusted_vs_reported_mismatch"

    q_seg = bool(_SEGMENT_RE.search(query))
    c_seg = bool(_SEGMENT_RE.search(label_ctx))
    if q_seg and _CONSOLIDATED_RE.search(label_ctx) and not c_seg:
        return "segment_vs_consolidated_mismatch"
    if not q_seg and c_seg and item.source_section != "notes":
        return "consolidated_vs_segment_mismatch"

    if _CASH_CAPEX_RE.search(query) and (
        _NONCASH_RE.search(label_ctx)
        or (item.source_section == "balance" and "property" in label_ctx.lower())
    ):
        return "cash_capex_vs_noncash_asset_mismatch"
    return None


def adaptive_retrieve_candidates(
    items: list[DisclosureItem],
    query: str,
    *,
    period: str | None = None,
    currency: str | None = None,
    note_number: str | None = None,
    limit: int = 8,
) -> AdaptiveRetrievalResult:
    """Retrieve and semantically filter grounded disclosure candidates.

    Reuses app.retrieval.retrieve_disclosures (BM25 + metadata filters).
    Distinguishes semantically incompatible hits from extraction gaps and
    genuinely absent source evidence.
    """
    hits = retrieve_disclosures(
        items,
        query,
        note_number=note_number,
        evidence_types={"note_table_row", "narrative_fact", "narrative"},
        period=period,
        currency=currency,
        limit=limit,
    )
    if not hits and note_number is not None:
        # Check whether the terms exist under a different/missing note tag (extraction gap).
        unscoped = retrieve_disclosures(
            items,
            query,
            evidence_types={"note_table_row", "narrative_fact", "narrative"},
            period=period,
            currency=currency,
            limit=limit,
        )
        if unscoped:
            q_terms = set(tokenize(query)) - {"note", note_number.lower()}
            top_item = unscoped[0][0]
            top_toks = set(
                tokenize(f"{top_item.row_label or ''} {top_item.text or ''}")
            )
            if q_terms and len(q_terms & top_toks) >= min(2, len(q_terms)):
                return AdaptiveRetrievalResult(
                    outcome="extraction_gap",
                    rejected=[
                        AdaptiveCandidate(
                            disclosure=it,
                            score=sc,
                            compatible=False,
                            rejection_reason=f"note_tag_mismatch_expected_{note_number}_got_{it.note_number}",
                        )
                        for it, sc in unscoped[:3]
                    ],
                    reason=f"Matching terms found under note={top_item.note_number}, not Note {note_number}.",
                )
        return AdaptiveRetrievalResult(
            outcome="absent_from_source",
            reason=f"No grounded evidence found for Note {note_number} and query.",
        )

    accepted: list[AdaptiveCandidate] = []
    rejected: list[AdaptiveCandidate] = []
    for item, score in hits:
        rej = semantic_compatibility_check(query, item)
        cand = AdaptiveCandidate(
            disclosure=item,
            score=score,
            compatible=rej is None,
            rejection_reason=rej,
        )
        if rej is None:
            accepted.append(cand)
        else:
            rejected.append(cand)

    if accepted:
        return AdaptiveRetrievalResult(
            outcome="candidate_found",
            candidates=accepted,
            rejected=rejected,
            reason=f"Found {len(accepted)} semantically compatible grounded candidate(s).",
        )
    if rejected:
        return AdaptiveRetrievalResult(
            outcome="semantically_incompatible",
            rejected=rejected,
            reason="Candidate rows matched lexically but failed accounting semantics checks.",
        )
    return AdaptiveRetrievalResult(
        outcome="absent_from_source",
        reason="No matching grounded disclosure evidence found.",
    )
