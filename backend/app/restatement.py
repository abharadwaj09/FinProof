"""Deterministic restatement detection, pair resolution, and comparability checks."""

from __future__ import annotations

import re

from app.metrics import normalize
from app.models import DisclosureItem, Document, Fact

_RESTATE_QUERY_RE = re.compile(
    r"\b(?:restated|restatement|previously\s+reported|as\s+originally\s+reported|"
    r"originally\s+reported|reclassif(?:ied|ication)|prior[- ]period\s+(?:revision|adjustment)|"
    r"revision\s+of\s+prior)\b",
    re.IGNORECASE,
)
_ORIG_BASIS_RE = re.compile(
    r"\b(?:originally\s+reported|as\s+previously\s+reported|before\s+restatement|pre[- ]restatement)\b",
    re.IGNORECASE,
)
_RESTATED_BASIS_RE = re.compile(
    r"\b(?:restated\s+basis|after\s+restatement|on\s+a\s+restated\s+basis|using\s+restated)\b",
    re.IGNORECASE,
)
_RESTATE_TEXT_RE = re.compile(
    r"\b(?:restated|restatement|as\s+previously\s+reported|originally\s+reported|"
    r"reclassified|reclassification|revision\s+of\s+prior)\b",
    re.IGNORECASE,
)


def is_restatement_question(question: str) -> bool:
    return bool(_RESTATE_QUERY_RE.search(question))


def wants_original_basis(question: str) -> bool:
    return bool(_ORIG_BASIS_RE.search(question))


def wants_restated_basis(question: str) -> bool:
    return bool(_RESTATED_BASIS_RE.search(question))


def restatement_status_of(fact: Fact) -> str | None:
    if getattr(fact, "restated", False):
        return "restated"
    quals = getattr(fact, "qualifiers", None) or {}
    if quals.get("restatement_status") in {"restated", "original", "adjustment"}:
        return str(quals["restatement_status"])
    return None


def collect_restatement_disclosures(
    disclosures_by_doc: dict[str, list[DisclosureItem]],
    *,
    metric: str | None = None,
    period: str | None = None,
) -> list[DisclosureItem]:
    """Return verbatim narrative disclosures explaining restatements/reclassifications."""
    hits: list[DisclosureItem] = []
    metric_words = [w for w in (metric or "").lower().split("_") if len(w) > 2]
    for items in disclosures_by_doc.values():
        for it in items:
            if it.evidence_type not in {
                "restatement_narrative",
                "footnote_narrative",
                "mda_narrative",
                "policy_narrative",
            }:
                continue
            quals = it.qualifiers or {}
            if not (
                it.evidence_type == "restatement_narrative"
                or quals.get("restatement_disclosure")
                or _RESTATE_TEXT_RE.search(it.text)
            ):
                continue
            txt_low = (
                f"{it.note_title or ''} {it.subsection_title or ''} {it.text}".lower()
            )
            if period and period[-4:] not in txt_low and period.lower() not in txt_low:
                continue
            if metric_words and not any(w in txt_low for w in metric_words):
                continue
            hits.append(it)
    return hits


def resolve_restatement_pair(
    metric: str,
    period: str,
    docs: list[Document],
    facts_by_doc: dict[str, list[Fact]],
    disclosures_by_doc: dict[str, list[DisclosureItem]],
    question_norm: str,
) -> tuple[
    Fact | None,
    Document | None,
    Fact | None,
    Document | None,
    list[DisclosureItem],
    str | None,
]:
    """Resolve explicit (original, restated) evidence pair for a company, metric, and period.

    Supports both:
    - Same-document restatement schedules (two cells tagged original & restated)
    - Two-filing restatements (prior filing original figure + newer filing restated figure)
    """
    from app.question_parser.cross_doc import _all_known_facts

    orig_cands: list[tuple[Fact, Document]] = []
    rest_cands: list[tuple[Fact, Document]] = []
    untagged_by_doc: list[tuple[Fact, Document]] = []

    metric_aliases = {metric}
    if metric == "revenue":
        metric_aliases.update(
            {
                "revenue",
                "net_sales_excluding_other_income",
                "revenue_from_operations",
                "sales_and_other_operating_revenue",
            }
        )
    elif metric == "net_income":
        metric_aliases.update({"net_income", "profit_for_the_year"})

    for d in docs:
        all_f = _all_known_facts(d, facts_by_doc, disclosures_by_doc)
        for f in all_f:
            if f.period != period or (f.metric_normalized or "") not in metric_aliases:
                continue
            rstat = restatement_status_of(f)
            if rstat == "original":
                orig_cands.append((f, d))
            elif rstat == "restated":
                rest_cands.append((f, d))
            elif rstat != "adjustment":
                untagged_by_doc.append((f, d))

    # Cross-filing restatement: e.g., Filing 1 (older FY) has untagged original value,
    # while Filing 2 (newer FY) has restated value for the same prior period.
    if rest_cands and not orig_cands and untagged_by_doc:
        rest_doc_ids = {d.document_id for _, d in rest_cands}
        prior_doc_orig = [
            (f, d) for f, d in untagged_by_doc if d.document_id not in rest_doc_ids
        ]
        if prior_doc_orig:
            orig_cands = prior_doc_orig

    # Also allow single untagged value from same doc ONLY if it differs cleanly from restated cell
    if rest_cands and not orig_cands and len(untagged_by_doc) == 1:
        f_u, d_u = untagged_by_doc[0]
        if (f_u.value * f_u.scale) != (rest_cands[0][0].value * rest_cands[0][0].scale):
            orig_cands = [(f_u, d_u)]

    if not rest_cands or not orig_cands:
        notes = collect_restatement_disclosures(
            disclosures_by_doc, metric=metric, period=period
        )
        if not rest_cands and not orig_cands:
            return (
                None,
                None,
                None,
                None,
                notes,
                f"No restated and original comparison figures were found for {metric.replace('_', ' ')} in {period}.",
            )
        return (
            None,
            None,
            None,
            None,
            notes,
            f"Incomplete restatement evidence for {metric.replace('_', ' ')} in {period}: both original and restated figures are required.",
        )

    # Disambiguate ties cleanly or refuse ambiguity
    def _pick_single(cands: list[tuple[Fact, Document]], kind: str):
        if len(cands) == 1:
            return cands[0], None
        # Collapse identical statement vs footnote representations if values and scopes match
        vals = {
            (f.value * f.scale, f.scope, f.currency, f.reporting_basis)
            for f, _ in cands
        }
        if len(vals) == 1:
            stmt = [
                pair
                for pair in cands
                if getattr(pair[0], "source_kind", "statement") == "statement"
            ]
            return (stmt[0] if stmt else cands[0]), None
        return (
            None,
            f"Multiple ambiguous {kind} values found for {metric.replace('_', ' ')} in {period}.",
        )

    orig_picked, e_orig = _pick_single(orig_cands, "original")
    if e_orig or orig_picked is None:
        return None, None, None, None, [], e_orig
    rest_picked, e_rest = _pick_single(rest_cands, "restated")
    if e_rest or rest_picked is None:
        return None, None, None, None, [], e_rest

    f_orig, d_orig = orig_picked
    f_rest, d_rest = rest_picked
    notes = collect_restatement_disclosures(
        disclosures_by_doc, metric=metric, period=period
    )
    if (f_orig.currency and f_rest.currency and f_orig.currency != f_rest.currency) or (
        f_orig.scope != f_rest.scope
    ):
        return (
            None,
            None,
            None,
            None,
            notes,
            "Original and restated figures report incompatible currency or scope.",
        )
    if len({d.document_id for d in (d_orig, d_rest)}) > 1 and (
        f_orig.reporting_basis != f_rest.reporting_basis
        or f_orig.reporting_basis in {"unspecified", "disclosed", None, ""}
    ):
        return (
            None,
            None,
            None,
            None,
            notes,
            "Cannot compare restatements across filings with incompatible or unspecified accounting basis.",
        )
    return f_orig, d_orig, f_rest, d_rest, notes, None


def extract_metric_and_period(question: str) -> tuple[str | None, str | None]:
    from app.question_parser.cross_doc import _detect_metrics
    from app.question_parser.rules import YEAR

    q_norm = normalize(question)
    metrics = [m for m in _detect_metrics(question) if not m.startswith("__")]
    yrs = ["FY" + y for y in YEAR.findall(q_norm)]
    uniq_p = list(dict.fromkeys(yrs))
    return (
        metrics[0] if len(metrics) == 1 else None,
        uniq_p[0] if len(uniq_p) == 1 else None,
    )
