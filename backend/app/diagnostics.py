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


def _fact_semantic_compatible(query: str, fact: Fact) -> str | None:
    """Apply accounting semantic guards to a raw primary-statement Fact."""
    label_ctx = " ".join(
        p
        for p in (fact.metric_raw or "", fact.section or "", fact.statement or "")
        if p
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
    if q_adj != c_adj:
        return "adjusted_vs_reported_mismatch"
    q_seg = bool(_SEGMENT_RE.search(query))
    c_seg = bool(_SEGMENT_RE.search(label_ctx))
    if q_seg and not c_seg and fact.scope == "consolidated":
        return "segment_vs_consolidated_mismatch"
    if not q_seg and c_seg:
        return "consolidated_vs_segment_mismatch"
    if _CASH_CAPEX_RE.search(query) and (
        _NONCASH_RE.search(label_ctx) or fact.statement == "balance"
    ):
        return "cash_capex_vs_noncash_asset_mismatch"
    return None


def _extract_single_fy(query: str) -> str | None:
    years = sorted(set(re.findall(r"\b(?:fy\s*)?(20\d\d)\b", query, re.IGNORECASE)))
    return f"FY{years[0]}" if len(years) == 1 else None


def _extract_note_number(query: str) -> str | None:
    m = re.search(r"\bnote\s+([1-9]\d?(?:\.\d{1,2})?)\b", query, re.IGNORECASE)
    return m.group(1) if m else None


def _extract_requested_label_tokens(query: str, company: str = "") -> set[str]:
    comp_toks = set(tokenize(company)) if company else set()
    q_toks = set(tokenize(query))
    drop = comp_toks | {
        "total",
        "reported",
        "filing",
        "statement",
        "statements",
        "income",
        "balance",
        "sheet",
        "cash",
        "flow",
        "flows",
        "consolidated",
        "amount",
        "value",
    }
    return {t for t in q_toks if not t.isdigit() and t not in drop}


def recover_unclassified_fact(
    rows: list[Fact],
    query: str,
    company: str = "",
    *,
    embedding_provider=None,
) -> tuple[Fact | None, str]:
    """Recover a uniquely grounded raw Fact when canonical RuleParser mapping misses.

    Never auto-verifies: caller must pass the returned Fact through independent
    lookup/PDF verification. Supports optional lightweight dense reranking via
    the existing FastEmbedProvider when enabled.
    """
    if _extract_note_number(query):
        return None, "note_scoped_query"
    if re.search(
        r"\b(?:excluding|except|minus|less|plus|ratio|margin|growth|change|difference|percent(?:age)?)\b",
        query,
        re.IGNORECASE,
    ):
        return None, "non_lookup_query"
    period = _extract_single_fy(query)
    if not period:
        return None, "missing_single_period"
    req_toks = _extract_requested_label_tokens(query, company)
    if not req_toks:
        return None, "no_metric_terms"

    period_rows = [
        f
        for f in rows
        if f.period == period
        and f.metric_raw
        and f.value is not None
        and f.value.is_finite()
    ]
    if not period_rows:
        return None, "absent_period"

    # Prefer lexical candidates first (exact content-token overlap or phrase match).
    norm_q = " ".join(re.findall(r"[a-z]+", query.lower()))
    scored: list[tuple[float, Fact]] = []
    rejected_compat = 0
    for f in period_rows:
        raw_norm = " ".join(re.findall(r"[a-z]+", (f.metric_raw or "").lower()))
        lbl_toks = set(tokenize(f"{f.metric_raw or ''} {f.section or ''}"))
        overlap = req_toks & lbl_toks
        phrase_hit = len(raw_norm) >= 8 and raw_norm in norm_q
        min_cov = 1.0 if len(req_toks) == 1 else (len(overlap) / len(req_toks))
        if not phrase_hit and (
            len(overlap) < 2 and not (len(req_toks) == 1 and len(overlap) == 1)
        ):
            continue
        if not phrase_hit and min_cov < 0.65:
            continue
        if _fact_semantic_compatible(query, f) is not None:
            rejected_compat += 1
            continue
        lex_score = (2.0 if phrase_hit else 0.0) + len(overlap) + min_cov
        if f.metric_normalized is None:
            lex_score += 0.25  # Slightly prefer previously unclassified raw rows
        scored.append((lex_score, f))

    # Optional lightweight dense semantic fallback when enabled and lexical found nothing.
    if (
        not scored
        and embedding_provider is not None
        and getattr(embedding_provider, "available", False)
    ):
        cand_texts = [
            f"{f.statement or 'statement'} | {f.section or ''} | {f.metric_raw}"
            for f in period_rows
        ]
        q_vec = embedding_provider.embed_query(query)
        d_vecs = embedding_provider.embed_documents(cand_texts)
        if q_vec and len(d_vecs) == len(period_rows):
            sims: list[tuple[float, Fact]] = []
            for f, dv in zip(period_rows, d_vecs, strict=True):
                sim = sum(a * b for a, b in zip(q_vec, dv, strict=True))
                if sim >= 0.72:
                    if _fact_semantic_compatible(query, f) is not None:
                        rejected_compat += 1
                        continue
                    sims.append((sim, f))
            sims.sort(key=lambda x: x[0], reverse=True)
            if sims and (len(sims) == 1 or sims[0][0] - sims[1][0] >= 0.05):
                return sims[0][1], "recovered_semantic_raw_fact"
            if len(sims) > 1:
                return None, "ambiguous_financial_metric"

    if not scored:
        return None, (
            "semantically_incompatible" if rejected_compat > 0 else "absent_from_source"
        )

    scored.sort(key=lambda x: x[0], reverse=True)
    top_score = scored[0][0]
    ties = [f for s, f in scored if abs(s - top_score) < 1e-6]
    uniq_vals = {(f.value, f.currency, f.scale) for f in ties}
    if len(uniq_vals) > 1:
        return None, "ambiguous_financial_metric"
    return ties[0], "recovered_raw_fact"


def classify_refusal_reason(
    query: str,
    rows: list[Fact],
    disclosures: list[DisclosureItem],
    *,
    pages: list[str] | None = None,
) -> tuple[str, str]:
    """Classify why a question could not be answered without inventing evidence."""
    period = _extract_single_fy(query)
    note_num = _extract_note_number(query)
    diag = diagnose_extraction(rows, disclosures, pages)
    ad = adaptive_retrieve_candidates(
        disclosures, query, period=period, note_number=note_num
    )
    if ad.outcome == "extraction_gap":
        return "extraction_gap", ad.reason
    if ad.outcome == "semantically_incompatible":
        return "semantically_incompatible", ad.reason
    if diag.unrecognized_statement_pages and (
        "statement" in query.lower()
        or "revenue" in query.lower()
        or "cash" in query.lower()
    ):
        return (
            "extraction_gap",
            f"Unrecognized statement-like page(s) detected: {diag.unrecognized_statement_pages[:3]}.",
        )
    if diag.facts_missing_metadata > 0 and period:
        p_rows = [f for f in rows if f.period == period]
        if any(f.currency is None or f.scale is None for f in p_rows):
            return (
                "missing_metadata",
                "Matching period facts are missing currency or scale metadata.",
            )
    return (
        "absent_from_source",
        "No grounded matching financial evidence found in parsed filing.",
    )
