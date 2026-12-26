"""Regression tests for Phase 22K answer-type routing, adaptive multi-hop recovery, and semantic safety."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

from app.diagnostics import (
    _fact_semantic_compatible,
    classify_refusal_reason,
    recover_multihop_operands,
)
from app.narrative import classify_answer_type, requests_narrative


def _fact(**kwargs):
    defaults = {
        "fact_id": "f1",
        "document_id": "doc1",
        "company": "Acme Corp",
        "statement": "income",
        "section": None,
        "metric_raw": "Operating income",
        "metric_normalized": None,
        "value": Decimal(28110),
        "raw_text": "28,110",
        "scale": 1000000,
        "currency": "USD",
        "fact_type": "monetary",
        "period": "FY2026",
        "scope": "consolidated",
        "restated": False,
        "pdf_page_index": 76,
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def test_answer_type_routing_separates_numerical_narrative_and_legal_advice():
    numerical_qs = [
        "What was Visa litigation provision in FY2026?",
        "How much restructuring expense was recorded in FY2025?",
        "What was the regulatory penalty in FY2024?",
        "How much was accrued for environmental remediation in FY2023?",
        "What was the settlement amount in FY2024?",
    ]
    for q in numerical_qs:
        assert classify_answer_type(q) == "numerical", f"Bad type for: {q}"
        assert requests_narrative(q) is False, f"Should not route to narrative: {q}"

    narrative_qs = [
        "Describe the company's pending litigation.",
        "Summarize its disclosed regulatory risks.",
        "What does the report say about environmental obligations?",
        "What did Zenith Corp disclose under Item 3 Legal Proceedings and what exceptions or qualifiers apply?",
    ]
    for q in narrative_qs:
        assert classify_answer_type(q) == "narrative", f"Bad type for: {q}"
        assert requests_narrative(q) is True, f"Should route to narrative: {q}"

    assert (
        classify_answer_type(
            "Should Visa settle its pending litigation or will it prevail in court?"
        )
        == "legal_advice_refusal"
    )


def test_recover_multihop_operands_operating_margin_and_current_ratio():
    f_op = _fact(
        fact_id="f_op",
        metric_raw="Operating income",
        metric_normalized=None,
        value=Decimal(28110),
    )
    f_rev = _fact(
        fact_id="f_rev",
        metric_raw="Net revenue",
        metric_normalized="revenue",
        value=Decimal(45903),
    )
    parsed = SimpleNamespace(
        operation="margin", metrics=["operating_income", "revenue"], periods=["FY2026"]
    )
    prog, ops, reason = recover_multihop_operands(
        "What was Acme Corp operating margin in FY2026?",
        parsed,
        [f_op, f_rev],
        "Acme Corp",
    )
    assert prog == "margin(f_op,f_rev)"
    assert [o.fact_id for o in ops] == ["f_op", "f_rev"]
    assert reason == "recovered_multihop"

    f_ca = _fact(
        fact_id="f_ca",
        statement="balance",
        metric_raw="Total current assets",
        value=Decimal(30000),
    )
    f_cl = _fact(
        fact_id="f_cl",
        statement="balance",
        metric_raw="Total current liabilities",
        value=Decimal(15000),
    )
    p_cr = SimpleNamespace(operation="ratio", metrics=[], periods=["FY2026"])
    prog2, _, _ = recover_multihop_operands(
        "What was Acme Corp current ratio in FY2026?", p_cr, [f_ca, f_cl], "Acme Corp"
    )
    assert prog2 == "ratio(f_ca,f_cl)"

    # Ambiguous duplicate values must refuse safely
    f_op_dup = _fact(
        fact_id="f_op2",
        metric_raw="Operating income",
        metric_normalized=None,
        value=Decimal(29000),
    )
    prog_amb, _, amb_reason = recover_multihop_operands(
        "What was Acme Corp operating margin in FY2026?",
        parsed,
        [f_op, f_op_dup, f_rev],
        "Acme Corp",
    )
    assert prog_amb is None
    assert "ambiguous" in amb_reason


def test_strengthened_semantic_hard_negative_guards():
    noncur = _fact(statement="balance", metric_raw="Long-term debt due after one year")
    assert (
        _fact_semantic_compatible("current debt", noncur)
        == "current_vs_noncurrent_mismatch"
    )

    settle = _fact(statement="cash_flow", metric_raw="Cash paid for settlements")
    assert (
        _fact_semantic_compatible("litigation provision", settle)
        == "provision_vs_settlement_payment_mismatch"
    )

    cgo = _fact(
        statement="cash_flow",
        metric_raw="Cash generated from operations before interest and tax",
    )
    assert (
        _fact_semantic_compatible("net cash from operating activities", cgo)
        == "operating_cash_flow_vs_before_tax_interest_mismatch"
    )

    other_recv = _fact(
        statement="balance", metric_raw="Other receivables and prepayments"
    )
    assert (
        _fact_semantic_compatible("trade receivables", other_recv)
        == "trade_vs_broader_receivables_mismatch"
    )


def test_classify_refusal_distinguishes_not_located_from_confirmed_absence():
    f_ok = _fact()
    # Period exists and term appears on page -> evidence_not_located (NOT confirmed_absence!)
    cat_nl, _ = classify_refusal_reason(
        "What was Acme Corp restructuring charge in FY2026?",
        [f_ok],
        [],
        pages=["Acme Corp reported a restructuring charge during the year."],
    )
    assert cat_nl == "evidence_not_located"

    # Nonexistent future year -> confirmed_absence
    cat_yr, _ = classify_refusal_reason(
        "What was Acme Corp revenue in FY2029?", [f_ok], []
    )
    assert cat_yr == "confirmed_absence"

    # Zero query term hits anywhere in document text -> confirmed_absence
    cat_abs, _ = classify_refusal_reason(
        "What was Acme Corp cryptocurrency holdings?",
        [f_ok],
        [],
        pages=["Consolidated statements of operations for Acme Corp."],
    )
    assert cat_abs == "confirmed_absence"
