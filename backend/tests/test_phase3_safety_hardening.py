"""Team 4 Phase 3 safety hardening tests:
- Task 2: Existing stock/flow fiscal continuity & operand validation (note: Team 2
  AST contract for inventory_turnover / return_on_assets was NOT yet provided, so
  these test the existing verifier contract only).
- Task 3: Disclosure proper-name false-refusal reassessment.
- Task 4: Disclosure currency ambiguity validation (CAD/AUD with $ / dollars).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.calculation_engine.evaluator import evaluate
from app.calculation_engine.parser import parse
from app.verification.checks import dimension, valid_unit
from app.verification.question import disclosure_question_check
from app.verification.temporal import annual_stock_flow


def _mk_fact(**overrides):
    data = {
        "fact_id": "f",
        "document_id": "d1",
        "company": "Acme Corp",
        "metric_raw": "Metric",
        "metric_normalized": "inventory",
        "period": "FY2024",
        "period_type": "instant",
        "period_start_date": None,
        "period_end_date": date(2024, 12, 31),
        "value": Decimal(100),
        "raw_text": "100",
        "scale": 1000000,
        "currency": "USD",
        "fact_type": "monetary",
        "statement": "balance",
        "section": "Current assets",
        "scope": "consolidated",
        "reporting_basis": "US GAAP",
        "restated": False,
        "extraction_method": "pymupdf.tables.v1",
        "pdf_page_index": 0,
        "bbox": [0, 0, 10, 10],
    }
    data.update(overrides)
    return SimpleNamespace(**data)


def _mk_disc(**overrides):
    data = {
        "disclosure_id": "d_1",
        "document_id": "d1",
        "evidence_type": "footnote_table_cell",
        "source_section": "notes",
        "note_number": "5",
        "note_title": "Other Disclosures",
        "subsection_title": "",
        "table_id": "t1",
        "row_label": "Item",
        "col_label": "FY2024",
        "metric_key": "item_value",
        "period": "FY2024",
        "numeric_value": Decimal(100),
        "raw_text": "100",
        "scale": 1000000,
        "currency": "USD",
        "unit": "USD",
        "pdf_page_index": 5,
        "printed_page_number": 6,
        "bbox": [10, 10, 50, 20],
        "scope": "consolidated",
        "qualifiers": {"scope": "consolidated"},
        "text": "Item 100",
        "restated": False,
        "extraction_method": "pymupdf.disclosures.v1",
        "extraction_confidence": 0.95,
    }
    data.update(overrides)
    return SimpleNamespace(**data)


# --- Task 2: Fiscal continuity on existing stock/flow verifier ---


@pytest.mark.parametrize(
    "name,prev_end,cur_end,flow_start,flow_end,expected",
    [
        (
            "standard_annual",
            date(2023, 12, 31),
            date(2024, 12, 31),
            date(2024, 1, 1),
            date(2024, 12, 31),
            True,
        ),
        (
            "52_week_fy",
            date(2023, 12, 30),
            date(2024, 12, 28),
            date(2023, 12, 31),
            date(2024, 12, 28),
            True,
        ),
        (
            "53_week_fy",
            date(2023, 12, 30),
            date(2025, 1, 4),
            date(2023, 12, 31),
            date(2025, 1, 4),
            True,
        ),
        (
            "non_calendar_fy",
            date(2023, 9, 30),
            date(2024, 9, 30),
            date(2023, 10, 1),
            date(2024, 9, 30),
            True,
        ),
        (
            "18_month_gap",
            date(2023, 6, 30),
            date(2024, 12, 31),
            date(2024, 1, 1),
            date(2024, 12, 31),
            False,
        ),
        (
            "quarterly_numerator",
            date(2023, 12, 31),
            date(2024, 12, 31),
            date(2024, 10, 1),
            date(2024, 12, 31),
            False,
        ),
        (
            "incompatible_balance_end",
            date(2023, 12, 31),
            date(2024, 11, 30),
            date(2024, 1, 1),
            date(2024, 12, 31),
            False,
        ),
        (
            "duplicate_balance_dates",
            date(2024, 12, 31),
            date(2024, 12, 31),
            date(2024, 1, 1),
            date(2024, 12, 31),
            False,
        ),
        (
            "missing_balance_date",
            None,
            date(2024, 12, 31),
            date(2024, 1, 1),
            date(2024, 12, 31),
            False,
        ),
    ],
)
def test_annual_stock_flow_fiscal_continuity(
    name, prev_end, cur_end, flow_start, flow_end, expected
):
    inv_p = _mk_fact(fact_id="ip", period="FY2023", period_end_date=prev_end)
    inv_c = _mk_fact(fact_id="ic", period="FY2024", period_end_date=cur_end)
    cogs = _mk_fact(
        fact_id="c",
        metric_normalized="cost_of_revenue",
        statement="income",
        section="Income",
        period="FY2024",
        period_type="duration",
        period_start_date=flow_start,
        period_end_date=flow_end,
    )
    al = annual_stock_flow(
        parse("ratio(c,average(ip,ic))"), {"c": cogs, "ip": inv_p, "ic": inv_c}
    )
    assert al.applicable is True, name
    assert (al.anchor is not None) is expected, name


def test_stock_flow_rejects_zero_average_and_wrong_dimension():
    inv_p = _mk_fact(
        fact_id="ip",
        period="FY2023",
        period_end_date=date(2023, 12, 31),
        value=Decimal(0),
    )
    inv_c = _mk_fact(
        fact_id="ic",
        period="FY2024",
        period_end_date=date(2024, 12, 31),
        value=Decimal(0),
    )
    cogs = _mk_fact(
        fact_id="c",
        metric_normalized="cost_of_revenue",
        statement="income",
        section="Income",
        period="FY2024",
        period_type="duration",
        period_start_date=date(2024, 1, 1),
        period_end_date=date(2024, 12, 31),
    )
    out = evaluate(
        parse("ratio(c,average(ip,ic))"), {"c": cogs, "ip": inv_p, "ic": inv_c}
    )
    assert getattr(out, "code", None) == "division_by_zero"
    assert dimension("ratio", [("monetary", "USD"), ("monetary", "USD")]) == (
        "ratio",
        None,
    )
    assert dimension("margin", [("monetary", "USD"), ("monetary", "USD")]) == (
        "percent",
        None,
    )


def test_margin_roa_enabled_for_exact_approved_contract():
    # Updated in Phase 4 after Team 2 supplied the exact ROA AST contract.
    ni = _mk_fact(
        fact_id="ni",
        metric_normalized="net_income",
        statement="income",
        section="Income",
        period="FY2024",
        period_type="duration",
        period_start_date=date(2024, 1, 1),
        period_end_date=date(2024, 12, 31),
        value=Decimal(-50),
    )
    ta_p = _mk_fact(
        fact_id="tp",
        metric_normalized="total_assets",
        section="Assets",
        period="FY2023",
        period_end_date=date(2023, 12, 31),
        value=Decimal(1000),
    )
    ta_c = _mk_fact(
        fact_id="tc",
        metric_normalized="total_assets",
        section="Assets",
        period="FY2024",
        period_end_date=date(2024, 12, 31),
        value=Decimal(1200),
    )
    al = annual_stock_flow(
        parse("margin(ni,average(tp,tc))"), {"ni": ni, "tp": ta_p, "tc": ta_c}
    )
    assert al.applicable is True
    assert al.anchor is not None


# --- Task 3: Proper-name false-refusal reassessment ---


@pytest.mark.parametrize(
    "question,note_title,row_label",
    [
        (
            "In Note 5, what was Research and Development expense in FY2024?",
            "Research and Development",
            "Research and Development expense",
        ),
        (
            "In Note 5, what was the Defined Benefit Pension Plan obligation in FY2024?",
            "Employee Benefits",
            "Defined Benefit Pension Plan obligation",
        ),
        (
            "In Note 5, what was Consumer Banking revenue in FY2024?",
            "Disaggregated Revenue",
            "Consumer Banking",
        ),
        (
            "In Note 5, what was CloudCore revenue in FY2024?",
            "Product Revenue",
            "CloudCore",
        ),
        (
            "In Note 5, what were European Union deferred tax assets in FY2024?",
            "Income Taxes",
            "European Union deferred tax assets",
        ),
        (
            "In Note 5, what was Adjusted EBITDA in FY2024?",
            "Segment Metrics",
            "Adjusted EBITDA",
        ),
        (
            "In Note 5, what was the Annual Bonus accrual in FY2024?",
            "Compensation",
            "Bonus accrual",
        ),
    ],
)
def test_disclosure_question_check_allows_legitimate_financial_terminology(
    question: str, note_title: str, row_label: str
):
    f = _mk_fact()
    d = _mk_disc(note_title=note_title, row_label=row_label)
    c = disclosure_question_check(question, "Acme Corp", [f], [d], ["d_1"], None)
    assert c.passed, f"False refusal for {question!r}: {c.detail}"


@pytest.mark.parametrize(
    "question",
    [
        "What was IBM's CloudCore revenue in Note 5 for FY2024?",
        "What was Oracle CloudCore revenue in Note 5 for FY2024?",
        "What was EMEA segment CloudCore revenue in Note 5 for FY2024?",
    ],
)
def test_disclosure_question_check_rejects_foreign_issuers_and_segments(question: str):
    f = _mk_fact()
    d = _mk_disc(note_title="Product Revenue", row_label="CloudCore")
    c = disclosure_question_check(question, "Acme Corp", [f], [d], ["d_1"], None)
    assert not c.passed, f"Expected rejection for {question!r}, got {c}"


# --- Task 4: Currency ambiguity validation ---


@pytest.mark.parametrize(
    "caption",
    [
        "canadian dollars in millions",
        "australian dollars in millions",
        "CAD $ in millions",
        "AUD $ in millions",
        "CAD$ in millions",
        "AUD$ in millions",
    ],
)
def test_disclosure_valid_unit_rejects_foreign_dollar_captions_for_usd(caption: str):
    fact = _mk_fact(
        currency="USD", scale=1000000, extraction_method="pymupdf.disclosures.v1"
    )
    assert valid_unit(fact, caption) is False, (
        f"Accepted foreign-dollar caption {caption!r}"
    )


@pytest.mark.parametrize(
    "currency,caption,expected",
    [
        ("USD", "$ (in millions)", True),
        ("USD", "in USD millions (EUR conversion rate 0.91)", True),
        (
            "EUR",
            "in EUR millions (USD conversion rate 1.10)",
            False,
        ),  # conservative existing guard
    ],
)
def test_disclosure_valid_unit_multi_currency_behavior(
    currency: str, caption: str, expected: bool
):
    fact = _mk_fact(
        currency=currency, scale=1000000, extraction_method="pymupdf.disclosures.v1"
    )
    assert valid_unit(fact, caption) is expected
