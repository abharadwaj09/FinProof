"""Regression tests for ROA numerator ambiguity (Gate C) and Gate D full verifier."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pymupdf

from app.calculation_engine.parser import parse
from app.question_parser.rules import Catalog, RuleParser
from app.resolution import resolve
from app.verification.checks import status, verify
from app.verification.question import question_check


def _mk_fact(
    fid: str,
    *,
    document_id: str = "d1",
    company: str = "Walmart Inc.",
    statement: str,
    metric: str,
    metric_raw: str,
    period: str,
    period_type: str,
    end_d: str,
    val: str | int,
    scale: int = 1000000,
    currency: str = "USD",
    scope: str = "consolidated",
    reporting_basis: str = "US GAAP",
    restated: bool = False,
    fact_type: str = "monetary",
    section: str = "",
    pdf_page_index: int = 0,
    bbox: list[float] | None = None,
    raw_text: str | None = None,
):
    return SimpleNamespace(
        fact_id=fid,
        document_id=document_id,
        company=company,
        statement=statement,
        metric_normalized=metric,
        metric_raw=metric_raw,
        period=period,
        period_type=period_type,
        period_start_date=None,
        period_end_date=date.fromisoformat(end_d),
        value=Decimal(str(val)),
        raw_text=raw_text if raw_text is not None else str(val),
        currency=currency,
        scale=scale,
        fact_type=fact_type,
        scope=scope,
        reporting_basis=reporting_basis,
        restated=restated,
        section=section,
        pdf_page_index=pdf_page_index,
        bbox=bbox or [0.0, 0.0, 10.0, 10.0],
        extraction_method="pymupdf.table.v1",
        qualifiers={},
    )


def _walmart_roa_rows():
    return [
        _mk_fact(
            "ni_consol",
            statement="income",
            metric="income_including_noncontrolling_interests",
            metric_raw="Consolidated net income",
            period="FY2025",
            period_type="duration",
            end_d="2025-01-31",
            val=20157,
            raw_text="20,157",
        ),
        _mk_fact(
            "ni_parent",
            statement="income",
            metric="net_income",
            metric_raw="Consolidated net income attributable to Walmart",
            period="FY2025",
            period_type="duration",
            end_d="2025-01-31",
            val=19436,
            raw_text="19,436",
        ),
        _mk_fact(
            "assets_24",
            statement="balance",
            metric="total_assets",
            metric_raw="Total assets",
            period="FY2024",
            period_type="instant",
            end_d="2024-01-31",
            val=252399,
            raw_text="252,399",
        ),
        _mk_fact(
            "assets_25",
            statement="balance",
            metric="total_assets",
            metric_raw="Total assets",
            period="FY2025",
            period_type="instant",
            end_d="2025-01-31",
            val=260823,
            raw_text="260,823",
        ),
    ]


def _catalog(rows):
    return Catalog(
        metrics=frozenset(r.metric_normalized for r in rows if r.metric_normalized),
        periods=tuple(sorted({r.period for r in rows}, reverse=True)),
    )


def test_1_ambiguous_walmart_roa_refused_by_resolver():
    rows = _walmart_roa_rows()
    q = "What was Walmart's return on assets (net income divided by average total assets) in FY2025?"
    parsed = RuleParser().parse(q, _catalog(rows))
    plan = resolve(q, parsed, rows, "Walmart Inc.")
    assert plan.formula is None
    assert plan.clarification is not None
    assert "noncontrolling" in plan.clarification.lower()


def test_2_single_net_income_roa_remains_resolved():
    rows = [
        _mk_fact(
            "ni_26",
            company="Apple Inc.",
            statement="income",
            metric="net_income",
            metric_raw="Net income",
            period="FY2026",
            period_type="duration",
            end_d="2026-09-26",
            val=132175,
        ),
        _mk_fact(
            "a_25",
            company="Apple Inc.",
            statement="balance",
            metric="total_assets",
            metric_raw="Total assets",
            period="FY2025",
            period_type="instant",
            end_d="2025-09-27",
            val=359241,
        ),
        _mk_fact(
            "a_26",
            company="Apple Inc.",
            statement="balance",
            metric="total_assets",
            metric_raw="Total assets",
            period="FY2026",
            period_type="instant",
            end_d="2026-09-26",
            val=404548,
        ),
    ]
    q = "What was Apple's return on assets (net income divided by average total assets) in FY2026?"
    parsed = RuleParser().parse(q, _catalog(rows))
    plan = resolve(q, parsed, rows, "Apple Inc.")
    assert plan.clarification is None
    assert plan.formula == "margin(ni_26,average(a_25,a_26))"
    qc = question_check(q, "Apple Inc.", rows, list(plan.ids), plan.formula)
    assert qc.passed is True


def test_3_explicit_parent_attributable_cannot_select_consolidated_income():
    rows = _walmart_roa_rows()
    q = "What was Walmart's return on assets (net income attributable to Walmart divided by average total assets) in FY2025?"
    qc = question_check(
        q,
        "Walmart Inc.",
        rows,
        ["ni_consol", "assets_24", "assets_25"],
        "margin(ni_consol,average(assets_24,assets_25))",
    )
    assert qc.passed is False


def test_4_explicit_consolidated_nci_cannot_substitute_parent_income():
    rows = _walmart_roa_rows()
    q = "What was Walmart's return on assets (net income including noncontrolling interests divided by average total assets) in FY2025?"
    parsed = RuleParser().parse(q, _catalog(rows))
    plan = resolve(q, parsed, rows, "Walmart Inc.")
    assert plan.formula is None
    assert plan.clarification is not None
    qc = question_check(
        q,
        "Walmart Inc.",
        rows,
        ["ni_parent", "assets_24", "assets_25"],
        "margin(ni_parent,average(assets_24,assets_25))",
    )
    assert qc.passed is False


def test_5_competing_facts_other_year_or_issuer_do_not_refuse():
    rows = [
        _mk_fact(
            "ni_25",
            statement="income",
            metric="net_income",
            metric_raw="Net income",
            period="FY2025",
            period_type="duration",
            end_d="2025-01-31",
            val=19436,
        ),
        # Different period
        _mk_fact(
            "ni_24_consol",
            statement="income",
            metric="income_including_noncontrolling_interests",
            metric_raw="Consolidated net income",
            period="FY2024",
            period_type="duration",
            end_d="2024-01-31",
            val=16270,
        ),
        # Different issuer
        _mk_fact(
            "other_consol",
            document_id="d2",
            company="Other Corp.",
            statement="income",
            metric="income_including_noncontrolling_interests",
            metric_raw="Consolidated net income",
            period="FY2025",
            period_type="duration",
            end_d="2025-01-31",
            val=99999,
        ),
        _mk_fact(
            "a_24",
            statement="balance",
            metric="total_assets",
            metric_raw="Total assets",
            period="FY2024",
            period_type="instant",
            end_d="2024-01-31",
            val=252399,
        ),
        _mk_fact(
            "a_25",
            statement="balance",
            metric="total_assets",
            metric_raw="Total assets",
            period="FY2025",
            period_type="instant",
            end_d="2025-01-31",
            val=260823,
        ),
    ]
    q = "What was Walmart's return on assets (net income divided by average total assets) in FY2025?"
    parsed = RuleParser().parse(q, _catalog(rows))
    plan = resolve(q, parsed, rows, "Walmart Inc.")
    assert plan.clarification is None
    assert plan.formula == "margin(ni_25,average(a_24,a_25))"


def test_6_equivalent_values_different_scales_not_treated_as_competing():
    rows = [
        _mk_fact(
            "ni_parent",
            statement="income",
            metric="net_income",
            metric_raw="Net income attributable to Walmart",
            period="FY2025",
            period_type="duration",
            end_d="2025-01-31",
            val=19436,
            scale=1000000,
        ),
        _mk_fact(
            "ni_consol_same",
            statement="income",
            metric="income_including_noncontrolling_interests",
            metric_raw="Consolidated net income",
            period="FY2025",
            period_type="duration",
            end_d="2025-01-31",
            val=19436000,
            scale=1000,
        ),
        _mk_fact(
            "a_24",
            statement="balance",
            metric="total_assets",
            metric_raw="Total assets",
            period="FY2024",
            period_type="instant",
            end_d="2024-01-31",
            val=252399,
            scale=1000000,
        ),
        _mk_fact(
            "a_25",
            statement="balance",
            metric="total_assets",
            metric_raw="Total assets",
            period="FY2025",
            period_type="instant",
            end_d="2025-01-31",
            val=260823,
            scale=1000000,
        ),
    ]
    q = "What was Walmart's return on assets (net income divided by average total assets) in FY2025?"
    parsed = RuleParser().parse(q, _catalog(rows))
    plan = resolve(q, parsed, rows, "Walmart Inc.")
    assert plan.clarification is None
    assert plan.formula == "margin(ni_parent,average(a_24,a_25))"


def test_7_direct_semantic_verification_rejects_ambiguous_walmart_plan():
    rows = _walmart_roa_rows()
    q = "What was Walmart's return on assets (net income divided by average total assets) in FY2025?"
    qc = question_check(
        q,
        "Walmart Inc.",
        rows,
        ["ni_parent", "assets_24", "assets_25"],
        "margin(ni_parent,average(assets_24,assets_25))",
    )
    assert qc.passed is False
    assert "noncontrolling" in qc.detail.lower()


def test_8_ordinary_net_income_lookup_unaffected():
    rows = _walmart_roa_rows()
    q = "What was Walmart's net income in FY2025?"
    parsed = RuleParser().parse(q, _catalog(rows))
    plan = resolve(q, parsed, rows, "Walmart Inc.")
    assert plan.clarification is None
    assert plan.ids == ("ni_parent",)
    qc = question_check(q, "Walmart Inc.", rows, list(plan.ids), plan.formula)
    assert qc.passed is True


def test_gate_d_inv_date_gap_18m_full_independent_verify(tmp_path: Path):
    """Replay exact inv_date_gap_18m metadata through full verify() bypassing planner."""
    pdf_path = tmp_path / "acme_gap_18m.pdf"
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.insert_text(
        (40, 50),
        "Acme Corp. Consolidated Financial Statements ($ in millions)",
        fontsize=11,
    )
    page.insert_text((40, 90), "Cost of goods sold", fontsize=10)
    page.insert_text((320, 90), "600", fontsize=10)
    page.insert_text((40, 130), "Inventories FY2024 (2024-06-30)", fontsize=10)
    page.insert_text((320, 130), "80", fontsize=10)
    page.insert_text((40, 160), "Inventories FY2025 (2025-12-31)", fontsize=10)
    page.insert_text((320, 160), "120", fontsize=10)
    b600 = list(page.search_for("600")[0])
    b80 = list(page.search_for("80")[0])
    b120 = list(page.search_for("120")[0])
    doc.save(pdf_path)
    doc.close()

    cogs25 = _mk_fact(
        "cogs25",
        document_id="d1",
        company="Acme Corp.",
        statement="income",
        metric="cost_of_revenue",
        metric_raw="Cost of goods sold",
        period="FY2025",
        period_type="duration",
        end_d="2025-12-31",
        val=600,
        bbox=b600,
    )
    inv24 = _mk_fact(
        "inv24",
        document_id="d1",
        company="Acme Corp.",
        statement="balance",
        metric="inventory",
        metric_raw="Inventories",
        period="FY2024",
        period_type="instant",
        end_d="2024-06-30",
        val=80,
        bbox=b80,
    )
    inv25 = _mk_fact(
        "inv25",
        document_id="d1",
        company="Acme Corp.",
        statement="balance",
        metric="inventory",
        metric_raw="Inventories",
        period="FY2025",
        period_type="instant",
        end_d="2025-12-31",
        val=120,
        bbox=b120,
    )
    tree = parse("ratio(cogs25,average(inv24,inv25))")
    checks = verify(
        tree,
        {"cogs25": cogs25, "inv24": inv24, "inv25": inv25},
        pdf_path,
        Decimal(6),
    )
    final = status(checks)
    failed = [(c.name, c.passed, c.detail) for c in checks if not c.passed]
    assert final == "insufficient_evidence", (
        f"Expected refusal, got {final}; checks={checks}"
    )
    assert any(name == "period" and passed is False for name, passed, _ in failed), (
        failed
    )
