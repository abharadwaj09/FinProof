"""Persistent regression and adversarial tests for Team 4 semantic verification guards."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.verification.checks import valid_unit
from app.verification.question import disclosure_question_check, question_check


def _make_fact(**overrides):
    data = {
        "fact_id": "f1",
        "document_id": "d1",
        "company": "Acme Corp",
        "metric_raw": "Revenue",
        "metric_normalized": "revenue",
        "period": "FY2024",
        "period_type": "duration",
        "period_start_date": date(2024, 1, 1),
        "period_end_date": date(2024, 12, 31),
        "value": Decimal(1000),
        "raw_text": "1,000",
        "scale": 1000000,
        "currency": "USD",
        "fact_type": "monetary",
        "statement": "income",
        "section": "Revenue",
        "scope": "consolidated",
        "reporting_basis": "US GAAP",
        "restated": False,
        "extraction_method": "pymupdf.tables.v1",
        "pdf_page_index": 0,
        "bbox": [0, 0, 10, 10],
    }
    data.update(overrides)
    return SimpleNamespace(**data)


def _make_disclosure_item(**overrides):
    data = {
        "disclosure_id": "d_1",
        "document_id": "d1",
        "evidence_type": "footnote_table_cell",
        "source_section": "notes",
        "note_number": "2",
        "note_title": "Revenue",
        "subsection_title": "",
        "table_id": "t1",
        "row_label": "iPhone",
        "col_label": "FY2024",
        "metric_key": "iphone_revenue",
        "period": "FY2024",
        "numeric_value": Decimal(500),
        "raw_text": "500",
        "scale": 1000000,
        "currency": "USD",
        "unit": "USD",
        "pdf_page_index": 5,
        "printed_page_number": 6,
        "bbox": [10, 10, 50, 20],
        "scope": "consolidated",
        "qualifiers": {"scope": "consolidated"},
        "text": "iPhone 500",
        "restated": False,
        "extraction_method": "pymupdf.disclosures.v1",
        "extraction_confidence": 0.95,
    }
    data.update(overrides)
    return SimpleNamespace(**data)


# --- Task 1: Disclosure issuer and segment verification ---


@pytest.mark.parametrize(
    "question",
    [
        "What was Microsoft iPhone revenue in FY2024?",
        "What was Alphabet's iPhone revenue in Note 2 for FY2024?",
        "What was EMEA segment iPhone revenue in FY2024?",
        "What was the North America division iPhone revenue in FY2024?",
        "What was standalone iPhone revenue in FY2024?",
    ],
)
def test_disclosure_question_check_rejects_wrong_issuer_or_scope(question: str):
    f24 = _make_fact(fact_id="f24", value=Decimal(1200), raw_text="1,200")
    fn = _make_disclosure_item()
    check = disclosure_question_check(question, "Acme Corp", [f24], [fn], ["d_1"], None)
    assert not check.passed, f"Expected rejection for {question!r}, got: {check}"


@pytest.mark.parametrize(
    "question",
    [
        "What was Acme Corp iPhone revenue in FY2024?",
        "What was iPhone revenue in FY2024?",
        "In Note 2, what was iPhone revenue in FY2024?",
        "What was consolidated iPhone revenue in FY2024?",
    ],
)
def test_disclosure_question_check_accepts_valid_lookup(question: str):
    f24 = _make_fact(fact_id="f24", value=Decimal(1200), raw_text="1,200")
    fn = _make_disclosure_item()
    check = disclosure_question_check(question, "Acme Corp", [f24], [fn], ["d_1"], None)
    assert check.passed, f"Expected pass for {question!r}, got: {check}"


def test_disclosure_question_check_accepts_component_share_and_reconciliation():
    rev24 = _make_fact(
        fact_id="rev24",
        metric_raw="Total net sales",
        metric_normalized="revenue",
        value=Decimal(1000),
        raw_text="1,000",
    )
    iphone = _make_disclosure_item(
        disclosure_id="d_ip",
        row_label="iPhone",
        metric_key="iphone_revenue",
        numeric_value=Decimal(600),
        raw_text="600",
    )
    mac = _make_disclosure_item(
        disclosure_id="d_mac",
        row_label="Mac",
        metric_key="mac_revenue",
        numeric_value=Decimal(400),
        raw_text="400",
    )
    share = disclosure_question_check(
        "What percentage of total net sales came from iPhone in FY2024?",
        "Acme Corp",
        [rev24],
        [iphone, mac],
        ["d_ip", "rev24"],
        "margin(d_ip,rev24)",
    )
    assert share.passed, share.detail

    reconcile = disclosure_question_check(
        "Reconcile total net sales against iPhone and Mac in FY2024.",
        "Acme Corp",
        [rev24],
        [iphone, mac],
        ["rev24", "d_ip", "d_mac"],
        "subtract(rev24,add(d_ip,d_mac))",
    )
    assert reconcile.passed, reconcile.detail


def test_disclosure_question_check_accepts_restatement_comparison():
    f_orig = _make_fact(
        fact_id="f_orig",
        metric_raw="Revenue",
        metric_normalized="revenue",
        value=Decimal(1000),
        raw_text="1,000",
        restated=False,
    )
    f_rest = _make_fact(
        fact_id="f_rest",
        metric_raw="Revenue (restated)",
        metric_normalized="revenue",
        value=Decimal(1050),
        raw_text="1,050",
        restated=True,
    )
    check = disclosure_question_check(
        "What was the restatement difference in revenue for FY2024?",
        "Acme Corp",
        [f_orig, f_rest],
        [],
        ["f_rest", "f_orig"],
        "subtract(f_rest,f_orig)",
    )
    assert check.passed, check.detail


# --- Task 2: Disclosure currency conflict validation ---


@pytest.mark.parametrize(
    "caption",
    [
        "in millions €",
        "in millions eur",
        "in millions euros",
        "in millions £",
        "in millions gbp",
        "in millions ₹",
        "in millions inr",
        "in millions cad",
        "in millions aud",
    ],
)
def test_disclosure_valid_unit_rejects_conflicting_currency_for_usd(caption: str):
    fact = _make_fact(
        currency="USD",
        scale=1000000,
        extraction_method="pymupdf.disclosures.v1",
    )
    assert valid_unit(fact, caption) is False, (
        f"Accepted conflicting caption {caption!r}"
    )


@pytest.mark.parametrize(
    "currency,scale,caption",
    [
        ("USD", 1000000, "$ (in millions)"),
        ("USD", 1000000, "usd millions"),
        ("USD", 1000000, "in usd millions (1 eur = 1.10 usd)"),
        ("EUR", 1000000, "€ in millions"),
        ("GBP", 1000, "£ in thousands"),
        ("INR", 10000000, "₹ in crore"),
    ],
)
def test_disclosure_valid_unit_accepts_matching_currency_and_fx_context(
    currency: str, scale: int, caption: str
):
    fact = _make_fact(
        currency=currency,
        scale=scale,
        extraction_method="pymupdf.disclosures.v1",
    )
    assert valid_unit(fact, caption) is True, f"Rejected valid caption {caption!r}"


def test_disclosure_valid_unit_rejects_wrong_scale_even_with_matching_currency():
    fact = _make_fact(
        currency="USD",
        scale=1000000,
        extraction_method="pymupdf.disclosures.v1",
    )
    assert valid_unit(fact, "$ (in thousands)") is False


# --- Task 3: Percentage, percentage-point, and basis-point checks ---


@pytest.mark.parametrize(
    "question",
    [
        "What was the change in revenue from FY2023 to FY2024 in units of percents?",
        "What was the change in revenue from FY2023 to FY2024 as a percentage?",
        "What was the percentage change in revenue from FY2023 to FY2024?",
        "What was the revenue change from FY2023 to FY2024 in %?",
    ],
)
def test_question_check_rejects_monetary_subtract_for_percent_change(question: str):
    f24 = _make_fact(
        fact_id="f24",
        period="FY2024",
        period_start_date=date(2024, 1, 1),
        period_end_date=date(2024, 12, 31),
        value=Decimal(1200),
        raw_text="1,200",
    )
    f23 = _make_fact(
        fact_id="f23",
        period="FY2023",
        period_start_date=date(2023, 1, 1),
        period_end_date=date(2023, 12, 31),
        value=Decimal(1000),
        raw_text="1,000",
    )
    check = question_check(
        question, "Acme Corp", [f24, f23], ["f24", "f23"], "subtract(f24,f23)"
    )
    assert not check.passed, f"Expected rejection for {question!r}, got: {check}"


def test_question_check_accepts_valid_percent_change_and_rejects_reversed_subtract():
    f24 = _make_fact(
        fact_id="f24",
        period="FY2024",
        period_start_date=date(2024, 1, 1),
        period_end_date=date(2024, 12, 31),
        value=Decimal(1200),
        raw_text="1,200",
    )
    f23 = _make_fact(
        fact_id="f23",
        period="FY2023",
        period_start_date=date(2023, 1, 1),
        period_end_date=date(2023, 12, 31),
        value=Decimal(1000),
        raw_text="1,000",
    )
    ok = question_check(
        "What was the percentage change in revenue from FY2023 to FY2024?",
        "Acme Corp",
        [f24, f23],
        ["f24", "f23"],
        "percent_change(f24,f23)",
    )
    assert ok.passed, ok.detail

    bad_sign = question_check(
        "What was the change in revenue from FY2023 to FY2024?",
        "Acme Corp",
        [f24, f23],
        ["f23", "f24"],
        "subtract(f23,f24)",
    )
    assert not bad_sign.passed, bad_sign.detail


def test_question_check_margin_change_rejects_percent_change_op():
    rev24 = _make_fact(
        fact_id="r24",
        metric_raw="Revenue",
        metric_normalized="revenue",
        period="FY2024",
        value=Decimal(1000),
        raw_text="1,000",
    )
    rev23 = _make_fact(
        fact_id="r23",
        metric_raw="Revenue",
        metric_normalized="revenue",
        period="FY2023",
        period_start_date=date(2023, 1, 1),
        period_end_date=date(2023, 12, 31),
        value=Decimal(800),
        raw_text="800",
    )
    oi24 = _make_fact(
        fact_id="o24",
        metric_raw="Operating income",
        metric_normalized="operating_income",
        period="FY2024",
        value=Decimal(200),
        raw_text="200",
    )
    oi23 = _make_fact(
        fact_id="o23",
        metric_raw="Operating income",
        metric_normalized="operating_income",
        period="FY2023",
        period_start_date=date(2023, 1, 1),
        period_end_date=date(2023, 12, 31),
        value=Decimal(120),
        raw_text="120",
    )
    check = question_check(
        "What was the operating margin change from FY2023 to FY2024 in percentage points?",
        "Acme Corp",
        [rev24, rev23, oi24, oi23],
        ["o24", "o23"],
        "percent_change(o24,o23)",
    )
    assert not check.passed, check.detail
