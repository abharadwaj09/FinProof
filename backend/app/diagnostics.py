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
_CURRENT_RE = re.compile(r"\bcurrent\b", re.IGNORECASE)
_NONCURRENT_RE = re.compile(r"\b(?:non[- ]?current|long[- ]?term)\b", re.IGNORECASE)
_PROVISION_RE = re.compile(r"\bprovisions?\b", re.IGNORECASE)
_SETTLEMENT_PAY_RE = re.compile(
    r"\b(?:settlement\s+payments?|cash\s+paid\s+for\s+settlements?|legal\s+costs?\s+paid)\b",
    re.IGNORECASE,
)
_BEFORE_TAX_INT_RE = re.compile(
    r"\b(?:before\s+(?:interest|tax|income\s+tax)|prior\s+to\s+(?:interest|tax)|generated\s+(?:from|by)\s+operations)\b",
    re.IGNORECASE,
)
_BROADER_RECV_RE = re.compile(
    r"\b(?:other\s+receivables?|prepayments?|finance\s+lease\s+receivables?|non[- ]?trade)\b",
    re.IGNORECASE,
)
_GENERIC_CONCEPT_TOKENS = frozenset(
    {
        "income",
        "balance",
        "cash",
        "sheet",
        "statement",
        "statements",
        "term",
        "short",
        "long",
        "net",
        "gross",
        "cost",
        "costs",
        "expense",
        "expenses",
        "total",
        "other",
        "sum",
        "from",
        "for",
        "of",
        "and",
        "with",
        "by",
        "in",
        "to",
        "less",
        "after",
        "before",
        "year",
        "years",
    }
)

# Canonical formula concepts for adaptive multi-hop operand recovery (zero company shortcuts).
_CONCEPT_SPECS: dict[str, tuple[str, set[str], tuple[str, ...]]] = {
    "operating_income": (
        "operating income operating profit income from operations",
        {"income"},
        (
            "operating income",
            "operating profit",
            "income from operations",
            "profit from operations",
        ),
    ),
    "gross_profit": (
        "gross profit gross margin",
        {"income"},
        ("gross profit",),
    ),
    "net_income": (
        "net income net earnings profit for the year",
        {"income"},
        ("net income", "net earnings", "profit for the year"),
    ),
    "revenue": (
        "total revenue net revenue net sales sales to customers turnover",
        {"income"},
        (
            "total revenue",
            "net revenue",
            "net revenues",
            "total net sales",
            "net sales",
            "revenues",
            "sales to customers",
            "turnover",
        ),
    ),
    "current_assets": (
        "total current assets",
        {"balance"},
        ("total current assets",),
    ),
    "current_liabilities": (
        "total current liabilities",
        {"balance"},
        ("total current liabilities",),
    ),
    "total_debt": (
        "total debt",
        {"balance"},
        ("total debt",),
    ),
    "equity": (
        "total equity shareholders equity stockholders equity",
        {"balance"},
        ("total equity", "total shareholders equity", "total stockholders equity"),
    ),
    "operating_cash_flow": (
        "net cash provided by operating activities net cash from operating activities",
        {"cash_flow"},
        (
            "net cash provided by operating activities",
            "net cash provided by used in operating activities",
            "net cash from operating activities",
            "net cash flows from operating activities",
        ),
    ),
    "capex": (
        "purchases of property plant and equipment capital expenditures capital spending additions to property plant and equipment",
        {"cash_flow"},
        (
            "purchases of property plant and equipment",
            "purchases of property equipment and technology",
            "additions to property plant and equipment",
            "capital expenditures",
            "capital spending",
        ),
    ),
}

DiagnosticOutcome = Literal[
    "candidate_found",
    "semantically_incompatible",
    "extraction_gap",
    "evidence_not_located",
    "confirmed_absence",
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
    q_cur = bool(_CURRENT_RE.search(query)) and not bool(_NONCURRENT_RE.search(query))
    q_non = bool(_NONCURRENT_RE.search(query))
    c_cur = bool(_CURRENT_RE.search(label_ctx)) and not bool(
        _NONCURRENT_RE.search(label_ctx)
    )
    c_non = bool(_NONCURRENT_RE.search(label_ctx))
    if q_cur and c_non:
        return "current_vs_noncurrent_mismatch"
    if q_non and c_cur:
        return "noncurrent_vs_current_mismatch"
    if _PROVISION_RE.search(query) and _SETTLEMENT_PAY_RE.search(label_ctx):
        return "provision_vs_settlement_payment_mismatch"
    if (
        "operating" in query.lower()
        and "cash" in query.lower()
        and _BEFORE_TAX_INT_RE.search(label_ctx)
    ):
        return "operating_cash_flow_vs_before_tax_interest_mismatch"
    if "trade receivable" in query.lower() and _BROADER_RECV_RE.search(label_ctx):
        return "trade_vs_broader_receivables_mismatch"
    q_low = query.lower()
    is_equity_capital_q = bool(
        re.search(
            r"\b(?:additional paid[- ]in capital|apic|par value|stockholders'? equity|shareholders'? equity)\b",
            q_low,
        )
    )
    is_share_count_q = (
        not is_equity_capital_q
        and bool(
            re.search(
                r"\b(?:(?:ordinary|common|basic|diluted|weighted[- ]average)\s+shares?\b|"
                r"number of shares?\b|shares? outstanding\b|share count\b)\b",
                q_low,
            )
        )
        and not re.search(r"\b(?:per share|eps|earnings per share)\b", q_low)
    )
    if is_share_count_q:
        if getattr(fact, "fact_type", None) != "count":
            return "share_count_vs_non_count_mismatch"
        # Never substitute weighted-average shares for point-in-time outstanding share counts.
        asks_wa = bool(re.search(r"\bweighted[- ]average\b", q_low))
        fact_metric = getattr(fact, "metric_normalized", None)
        if (
            not asks_wa
            and re.search(
                r"\b(?:ordinary|actual|ending|period[- ]end)?\s*shares?\s+outstanding\b|\bnumber of shares?\s+outstanding\b",
                q_low,
            )
            and fact_metric in {"shares_basic", "shares_diluted"}
        ):
            return "weighted_average_vs_actual_outstanding_shares_mismatch"
    is_eps_q = bool(re.search(r"\b(?:earnings per share|eps)\b", q_low))
    if is_eps_q and getattr(fact, "fact_type", None) != "per_share":
        return "eps_vs_non_per_share_mismatch"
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


def _resolve_concept_operand(
    metric: str,
    period: str,
    rows: list[Fact],
    company: str,
    *,
    embedding_provider=None,
) -> tuple[Fact | None, str]:
    """Resolve one canonical (metric, period) operand from canonical facts or grounded raw rows."""
    canon = [
        f
        for f in rows
        if f.period == period
        and f.metric_normalized == metric
        and f.value is not None
        and f.value.is_finite()
        and not getattr(f, "restated", False)
    ]
    if len({(f.value, f.currency, f.scale) for f in canon}) == 1 and canon:
        return canon[0], "canonical"
    if len({(f.value, f.currency, f.scale) for f in canon}) > 1:
        return None, "ambiguous_financial_metric"

    spec = _CONCEPT_SPECS.get(metric)
    if spec is None:
        return None, "unsupported_concept"
    desc, allowed_stmts, phrases = spec
    scoped_rows = [
        f
        for f in rows
        if f.period == period
        and f.statement in allowed_stmts
        and f.metric_raw
        and f.value is not None
        and f.value.is_finite()
        and not getattr(f, "restated", False)
    ]
    # Exact normalized label match against canonical accounting concept phrases (no company hacks).
    exact_hits: list[Fact] = []
    for f in scoped_rows:
        lbl = " ".join(re.findall(r"[a-z]+", (f.metric_raw or "").lower()))
        lbl = re.sub(r"\s+\d+$", "", lbl).strip()
        if lbl in phrases and _fact_semantic_compatible(desc, f) is None:
            exact_hits.append(f)
    if exact_hits:
        uniq = {(f.value, f.currency, f.scale) for f in exact_hits}
        if len(uniq) == 1:
            return exact_hits[0], "recovered_raw_operand"
        return None, "ambiguous_financial_metric"

    # Secondary bounded fallback to raw lexical/semantic recovery scoped strictly to allowed_stmts.
    fact, reason = recover_unclassified_fact(
        scoped_rows,
        f"{desc} {period}",
        company,
        embedding_provider=embedding_provider,
    )
    if fact is not None:
        return fact, reason
    return None, reason


def recover_multihop_operands(
    query: str,
    parsed,
    rows: list[Fact],
    company: str = "",
    *,
    embedding_provider=None,
) -> tuple[str | None, list[Fact], str]:
    """Build a typed calculation program by recovering missing raw operands safely.

    Caller MUST execute the returned program through run_program() so every
    operand undergoes full independent PDF source, bbox, unit, period, basis,
    and replay verification.
    """
    low = query.lower()
    periods = list(getattr(parsed, "periods", []) or [])
    if not periods:
        yr = _extract_single_fy(query)
        periods = [yr] if yr else []
    if not periods:
        return None, [], "missing_period"

    # 1. Margin / ratio single-period formula templates
    if len(periods) == 1:
        p = periods[0]
        formula_map: list[tuple[str, str, str, str]] = [
            (
                r"\boperating(?:\s+profit)?\s+margin\b",
                "margin",
                "operating_income",
                "revenue",
            ),
            (r"\bgross(?:\s+profit)?\s+margin\b", "margin", "gross_profit", "revenue"),
            (r"\bnet(?:\s+profit)?\s+margin\b", "margin", "net_income", "revenue"),
            (r"\bcurrent\s+ratio\b", "ratio", "current_assets", "current_liabilities"),
            (r"\bdebt[- ]to[- ]equity\b", "ratio", "total_debt", "equity"),
        ]
        for pat, op, num_m, den_m in formula_map:
            if re.search(pat, low):
                f_num, r1 = _resolve_concept_operand(
                    num_m, p, rows, company, embedding_provider=embedding_provider
                )
                f_den, r2 = _resolve_concept_operand(
                    den_m, p, rows, company, embedding_provider=embedding_provider
                )
                if f_num is None or f_den is None:
                    return None, [], f"missing_operand:{num_m}={r1},{den_m}={r2}"
                return (
                    f"{op}({f_num.fact_id},{f_den.fact_id})",
                    [f_num, f_den],
                    "recovered_multihop",
                )

    # 2. Two-period percent_change / difference for one concept
    metrics = list(getattr(parsed, "metrics", []) or [])
    if (
        len(metrics) == 1
        and len(periods) == 2
        and parsed.operation in {"percent_change", "difference"}
    ):
        m = metrics[0]
        p_new, p_old = sorted(periods, reverse=True)
        f_new, r1 = _resolve_concept_operand(
            m, p_new, rows, company, embedding_provider=embedding_provider
        )
        f_old, r2 = _resolve_concept_operand(
            m, p_old, rows, company, embedding_provider=embedding_provider
        )
        if f_new is None or f_old is None:
            return None, [], f"missing_operand:{p_new}={r1},{p_old}={r2}"
        op_fn = "percent_change" if parsed.operation == "percent_change" else "subtract"
        return (
            f"{op_fn}({f_new.fact_id},{f_old.fact_id})",
            [f_new, f_old],
            "recovered_multihop",
        )

    return None, [], "no_supported_formula"


def classify_refusal_reason(
    query: str,
    rows: list[Fact],
    disclosures: list[DisclosureItem],
    *,
    pages: list[str] | None = None,
) -> tuple[str, str]:
    """Classify why a question could not be answered without falsely asserting absence."""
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
    # Only claim confirmed_absence when the requested fiscal year is absent from ALL rows
    # OR full page text was checked and contains zero query content tokens.
    present_periods = {f.period for f in rows if f.period}
    if period and present_periods and period not in present_periods:
        return (
            "confirmed_absence",
            f"Fiscal period {period} is not present in the filing's extracted reporting periods.",
        )
    if pages:
        comp_toks = (
            set(tokenize(rows[0].company))
            if rows and getattr(rows[0], "company", None)
            else set()
        )
        q_toks = {
            t
            for t in tokenize(query)
            if not t.isdigit()
            and t not in _GENERIC_CONCEPT_TOKENS
            and t not in comp_toks
        }
        if q_toks:
            corpus = " ".join(pages).lower()
            if not any(t in corpus for t in q_toks):
                return (
                    "confirmed_absence",
                    "Requested metric terminology does not appear anywhere in the document text.",
                )
    return (
        "evidence_not_located",
        "Required evidence could not be located or verified in structured statements or disclosures.",
    )
