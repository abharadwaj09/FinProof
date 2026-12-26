"""Regression tests for Phase 22J adaptive raw-fact recovery, refusal diagnostics, and footer scale verification."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

from app.diagnostics import classify_refusal_reason, recover_unclassified_fact


def _fact(**kwargs):
    defaults = {
        "fact_id": "f1",
        "document_id": "doc1",
        "company": "Acme Corp",
        "statement": "income",
        "section": "Operating expenses",
        "metric_raw": "Restructuring and impairment charges",
        "metric_normalized": None,
        "value": Decimal(420),
        "raw_text": "420",
        "scale": 1000000,
        "currency": "USD",
        "fact_type": "monetary",
        "period": "FY2024",
        "scope": "consolidated",
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def test_recover_unclassified_fact_finds_unique_raw_row():
    f_restruct = _fact()
    f_other = _fact(
        fact_id="f2", metric_raw="Amortization of intangibles", value=Decimal(110)
    )
    hit, reason = recover_unclassified_fact(
        [f_restruct, f_other],
        "What were Acme Corp restructuring and impairment charges in FY2024?",
        "Acme Corp",
    )
    assert hit is not None
    assert hit.fact_id == "f1"
    assert reason == "recovered_raw_fact"


def test_recover_unclassified_fact_rejects_semantic_and_scope_conflicts():
    f_reported = _fact(metric_raw="Operating income", value=Decimal(5000))
    hit, reason = recover_unclassified_fact(
        [f_reported],
        "What was Acme Corp adjusted non-GAAP operating income in FY2024?",
        "Acme Corp",
    )
    assert hit is None
    assert reason == "semantically_incompatible"

    # Note-scoped queries must never be answered from primary statements.
    hit_note, reason_note = recover_unclassified_fact(
        [f_reported],
        "According to Note 99, what was operating income in FY2024?",
        "Acme Corp",
    )
    assert hit_note is None
    assert reason_note == "note_scoped_query"

    # Ambiguous ties with conflicting values must refuse.
    f1 = _fact(fact_id="f1", metric_raw="Other operating charges", value=Decimal(100))
    f2 = _fact(fact_id="f2", metric_raw="Other operating charges", value=Decimal(250))
    hit_amb, reason_amb = recover_unclassified_fact(
        [f1, f2],
        "What were Acme Corp other operating charges in FY2024?",
        "Acme Corp",
    )
    assert hit_amb is None
    assert reason_amb == "ambiguous_financial_metric"


def test_classify_refusal_reason_distinguishes_missing_metadata_and_absent():
    f_no_scale = _fact(scale=None)
    cat, _ = classify_refusal_reason(
        "What was Acme Corp unknown metric in FY2024?",
        [f_no_scale],
        [],
    )
    assert cat == "missing_metadata"

    f_ok = _fact()
    cat2, _ = classify_refusal_reason(
        "What was Acme Corp cryptocurrency holdings in FY2024?",
        [f_ok],
        [],
    )
    assert cat2 == "evidence_not_located"
