"""Regression coverage for annual stocks, flows, and day-count composition."""

from datetime import date
from decimal import Decimal

import pymupdf
import pytest

from app.calculation_engine.evaluator import Result, evaluate
from app.calculation_engine.parser import parse
from app.models import Fact
from app.question_parser.rules import Catalog, RuleParser
from app.resolution import resolve
from app.verification.checks import status, verify
from app.verification.question import question_check


@pytest.fixture
def annual_evidence(tmp_path):
    path = tmp_path / "annual_source.pdf"
    facts = {}
    specs = [
        ("F1", "10", "inventory", 2025, "balance"),
        ("F2", "20", "inventory", 2026, "balance"),
        ("F3", "100", "cost_of_revenue", 2026, "income"),
        ("F4", "80", "cost_of_revenue", 2025, "income"),
        ("F5", "8", "inventory", 2024, "balance"),
        ("F6", "30", "receivables", 2026, "balance"),
        ("F7", "15", "receivables", 2025, "balance"),
        ("F8", "200", "revenue", 2026, "income"),
        ("F9", "5", "payables", 2025, "balance"),
        ("F10", "15", "payables", 2026, "balance"),
    ]
    ends = {2024: date(2024, 9, 28), 2025: date(2025, 9, 27)}
    ends[2026] = date(2026, 9, 26)
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        for i, (key, raw, metric, year, statement) in enumerate(specs, 1):
            y = 40 * i
            page.insert_text((40, y), raw)
            facts[key] = Fact(
                fact_id=key,
                document_id="doc",
                company="Example Corp",
                scope="consolidated",
                reporting_basis="GAAP",
                restated=False,
                statement=statement,
                section="current" if statement == "balance" else "operations",
                metric_raw=metric,
                metric_normalized=metric,
                period=f"FY{year}",
                period_end_date=ends[year],
                period_type="instant" if statement == "balance" else "duration",
                value=Decimal(raw),
                raw_text=raw,
                scale=1,
                currency="USD",
                fact_type="monetary",
                pdf_page_index=0,
                bbox=[30, y - 20, 120, y + 8],
            )
        pdf.save(path)
    return facts, path


def _verify(program, evidence):
    facts, path = evidence
    tree = parse(program)
    result = evaluate(tree, facts)
    assert isinstance(result, Result)
    checks = verify(
        tree,
        facts,
        path,
        result.value,
        result_units=(result.result_type, result.unit),
    )
    return checks, result


@pytest.mark.parametrize(
    "program",
    [
        "ratio(average(F1,F2),F3)",
        "divide(F3,average(F2,F1))",
        "multiply(const(360,days),ratio(average(F1,F2),F3))",
        "multiply(const(365,days),ratio(average(F7,F6),F8))",
        (
            "subtract(add(multiply(const(365,days),ratio(average(F1,F2),F3)),"
            "multiply(const(365,days),ratio(average(F7,F6),F8))),"
            "multiply(const(365,days),ratio(average(F9,F10),F3)))"
        ),
    ],
)
def test_aligned_annual_stock_flow_and_day_components(annual_evidence, program):
    checks, _ = _verify(program, annual_evidence)
    assert status(checks) == "verified", checks


@pytest.mark.parametrize(
    "program",
    [
        "ratio(average(F1,F2),F4)",  # flow from the opening year
        "ratio(average(F5,F2),F3)",  # nonconsecutive balances
        "ratio(average(F1,F6),F3)",  # different stock metrics
        "ratio(average(F2,F2),F3)",  # duplicate closing balance
        (
            "add(multiply(const(365,days),ratio(average(F1,F2),F3)),"
            "multiply(const(360,days),ratio(average(F7,F6),F8)))"
        ),
        (
            "add(multiply(const(365,days),ratio(average(F1,F2),F3)),"
            "multiply(const(365,days),ratio(average(F5,F1),F4)))"
        ),
        (
            "subtract(add(multiply(const(365,days),ratio(average(F1,F2),F3)),"
            "multiply(const(365,days),ratio(average(F7,F6),F8))),"
            "multiply(const(360,days),ratio(average(F9,F10),F3)))"
        ),
    ],
)
def test_incompatible_fiscal_intervals_or_day_bases(annual_evidence, program):
    checks, _ = _verify(program, annual_evidence)
    by_name = {check.name: check for check in checks}
    assert by_name["recomputation"].passed
    assert not by_name["period"].passed
    assert status(checks) == "insufficient_evidence"


@pytest.mark.parametrize(
    "field,value",
    [
        ("period_end_date", None),
        ("period_end_date", date(2026, 10, 3)),
        ("period_start_date", date(2025, 10, 1)),
        ("period_type", "instant"),
    ],
)
def test_annual_alignment_requires_compatible_date_metadata(
    annual_evidence, field, value
):
    facts, _ = annual_evidence
    setattr(facts["F3"], field, value)
    checks, _ = _verify("ratio(average(F1,F2),F3)", annual_evidence)
    assert not next(c for c in checks if c.name == "period").passed
    assert status(checks) == "insufficient_evidence"


@pytest.mark.parametrize(
    "field,value",
    [
        ("scope", "standalone"),
        ("company", "Other Corp"),
        ("reporting_basis", "IFRS"),
        ("restated", True),
    ],
)
def test_annual_alignment_does_not_override_scope(annual_evidence, field, value):
    facts, _ = annual_evidence
    setattr(facts["F1"], field, value)
    checks, _ = _verify("ratio(average(F1,F2),F3)", annual_evidence)
    assert not next(c for c in checks if c.name == "scope").passed
    assert status(checks) == "insufficient_evidence"


@pytest.mark.parametrize(
    "program",
    [
        "add(F3,subtract(F2,F1))",
        "add(subtract(F2,F1),F3)",
        "add(F3,subtract(F8,F3))",  # ordinary same-year income formula
        "ratio(average(F9,F10),add(F3,subtract(F2,F1)))",
        "multiply(const(365,days),ratio(average(F9,F10),add(F3,subtract(F2,F1))))",
        (
            "subtract(add(multiply(const(365,days),ratio(average(F1,F2),F3)),"
            "multiply(const(365,days),ratio(average(F7,F6),F8))),"
            "multiply(const(365,days),ratio(average(F9,F10),"
            "add(F3,subtract(F2,F1)))))"
        ),
    ],
)
def test_verified_purchases_and_cash_conversion_cycle(annual_evidence, program):
    checks, _ = _verify(program, annual_evidence)
    assert status(checks) == "verified", checks


@pytest.mark.parametrize(
    "program",
    [
        "add(F3,subtract(F1,F2))",  # reversed inventory movement
        "add(F3,subtract(F2,F5))",  # nonconsecutive inventory
        "add(F4,subtract(F2,F1))",  # flow from the wrong fiscal year
        "add(F8,subtract(F2,F1))",  # revenue is not cost of revenue
        "add(F3,subtract(F6,F7))",  # receivables are not inventory
        "ratio(average(F6,F7),add(F3,subtract(F2,F1)))",  # not payable days
        (
            "add(multiply(const(360,days),ratio(average(F1,F2),F3)),"
            "multiply(const(365,days),ratio(average(F9,F10),"
            "add(F3,subtract(F2,F1)))))"
        ),
    ],
)
def test_purchases_temporal_proof_is_not_generic_mixed_period_math(
    annual_evidence, program
):
    checks, _ = _verify(program, annual_evidence)
    assert not next(c for c in checks if c.name == "period").passed
    assert status(checks) == "insufficient_evidence"


@pytest.mark.parametrize(
    "field,value",
    [
        ("scope", "standalone"),
        ("company", "Other Corp"),
        ("reporting_basis", "IFRS"),
        ("restated", True),
    ],
)
def test_purchases_does_not_bypass_scope(annual_evidence, field, value):
    facts, _ = annual_evidence
    setattr(facts["F1"], field, value)
    checks, _ = _verify("add(F3,subtract(F2,F1))", annual_evidence)
    assert not next(c for c in checks if c.name == "scope").passed
    assert status(checks) == "insufficient_evidence"


def test_purchases_rejects_nonpositive_derived_flow(annual_evidence):
    facts, _ = annual_evidence
    facts["F1"].value = Decimal(200)
    checks, _ = _verify("add(F3,subtract(F2,F1))", annual_evidence)
    assert not next(c for c in checks if c.name == "period").passed
    assert status(checks) == "insufficient_evidence"


def test_annual_ccc_semantic_verifier_rejects_changed_day_basis(annual_evidence):
    facts, _ = annual_evidence
    rows = list(facts.values())
    catalog = Catalog(
        tuple(sorted({f.metric_normalized for f in rows})),
        tuple(sorted({f.period for f in rows}, reverse=True)),
    )
    question = "Calculate CCC in FY2026 using estimated purchases and 365 days"
    parsed = RuleParser().parse(question, catalog)
    plan = resolve(question, parsed, rows, "Example Corp")
    assert plan.formula and len(plan.ids) == 8, plan
    assert question_check(question, "Example Corp", rows, plan.ids, plan.formula).passed
    # The 360-day program is structurally valid, but it is not the requested calculation.
    substituted = plan.formula.replace("const(365,days)", "const(360,days)")
    assert not question_check(
        question, "Example Corp", rows, plan.ids, substituted
    ).passed
    checks, _ = _verify(plan.formula, annual_evidence)
    assert status(checks) == "verified", checks


def test_operating_cash_flow_ratio_period_check_cannot_be_bypassed(annual_evidence):
    facts, _ = annual_evidence
    facts["F3"].metric_normalized = "operating_cash_flow"
    facts["F3"].statement = "cash_flow"
    facts["F2"].metric_normalized = "current_liabilities"
    checks, _ = _verify("ratio(F3,F2)", annual_evidence)
    assert next(c for c in checks if c.name == "period").passed
    facts["F3"].period_end_date = None
    checks, _ = _verify("ratio(F3,F2)", annual_evidence)
    assert not next(c for c in checks if c.name == "period").passed
    assert status(checks) == "insufficient_evidence"
