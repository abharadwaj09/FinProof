"""Team 4 Phase 4: Final formula compatibility and safety closure tests.

Covers Team 2's approved AST contract for:
- inventory_turnover: ratio(cost_of_revenue(FY), average(inventory(FY-1), inventory(FY)))
- return_on_assets:   margin(net_income(FY), average(total_assets(FY-1), total_assets(FY)))

Note: The original Team 2 diagnostic Fact payload for `inv_date_gap_18m` is not
included in this repository; the 549-day case below is a separately labeled
synthetic reproduction of the reported temporal pattern.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.calculation_engine.evaluator import evaluate
from app.calculation_engine.parser import parse
from app.verification.checks import Sources, status, verify
from app.verification.recompute import recompute_steps
from app.verification.temporal import annual_stock_flow


def _mk_fact(**overrides):
    val = overrides.get("value", Decimal(100))
    data = {
        "fact_id": "f",
        "document_id": "d1",
        "company": "Acme Corp",
        "metric_raw": "Metric",
        "metric_normalized": "inventory",
        "period": "FY2025",
        "period_type": "instant",
        "period_start_date": None,
        "period_end_date": date(2025, 12, 31),
        "value": val,
        "raw_text": str(val),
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


def _run_verify(prog: str, facts: dict):
    tree = parse(prog)
    res = evaluate(tree, facts)
    val = res.value if hasattr(res, "value") else None
    src = Sources(errors={}, captions={0: "consolidated in millions $"})
    checks = verify(tree, facts, None, val, sources=src)
    return status(checks), val, checks


# --- Section 2: Confirmed negative balance endpoint & average denominator bugs ---


def test_inventory_turnover_rejects_negative_average_denominator_case_a():
    """Case A: 600 / average(-200, 100) = -12 MUST be insufficient_evidence."""
    cogs = _mk_fact(
        fact_id="c25",
        metric_normalized="cost_of_revenue",
        statement="income",
        section="Income",
        period="FY2025",
        period_type="duration",
        period_start_date=date(2025, 1, 1),
        period_end_date=date(2025, 12, 31),
        value=Decimal(600),
    )
    i24 = _mk_fact(
        fact_id="i24",
        period="FY2024",
        period_end_date=date(2024, 12, 31),
        value=Decimal(-200),
    )
    i25 = _mk_fact(
        fact_id="i25",
        period="FY2025",
        period_end_date=date(2025, 12, 31),
        value=Decimal(100),
    )
    st, _, _ = _run_verify(
        "ratio(c25,average(i24,i25))", {"c25": cogs, "i24": i24, "i25": i25}
    )
    assert st == "insufficient_evidence"


def test_inventory_turnover_rejects_negative_opening_positive_average_case_b():
    """Case B: 600 / average(-20, 100) = 15 MUST be insufficient_evidence."""
    cogs = _mk_fact(
        fact_id="c25",
        metric_normalized="cost_of_revenue",
        statement="income",
        section="Income",
        period="FY2025",
        period_type="duration",
        period_start_date=date(2025, 1, 1),
        period_end_date=date(2025, 12, 31),
        value=Decimal(600),
    )
    i24 = _mk_fact(
        fact_id="i24",
        period="FY2024",
        period_end_date=date(2024, 12, 31),
        value=Decimal(-20),
    )
    i25 = _mk_fact(
        fact_id="i25",
        period="FY2025",
        period_end_date=date(2025, 12, 31),
        value=Decimal(100),
    )
    st, _, _ = _run_verify(
        "ratio(c25,average(i24,i25))", {"c25": cogs, "i24": i24, "i25": i25}
    )
    assert st == "insufficient_evidence"


def test_inventory_turnover_allows_explicit_zero_opening_rejects_both_zero():
    cogs = _mk_fact(
        fact_id="c25",
        metric_normalized="cost_of_revenue",
        statement="income",
        section="Income",
        period="FY2025",
        period_type="duration",
        period_start_date=date(2025, 1, 1),
        period_end_date=date(2025, 12, 31),
        value=Decimal(600),
    )
    i24_zero = _mk_fact(
        fact_id="i24",
        period="FY2024",
        period_end_date=date(2024, 12, 31),
        value=Decimal(0),
    )
    i25_pos = _mk_fact(
        fact_id="i25",
        period="FY2025",
        period_end_date=date(2025, 12, 31),
        value=Decimal(100),
    )
    st_ok, val_ok, _ = _run_verify(
        "ratio(c25,average(i24,i25))", {"c25": cogs, "i24": i24_zero, "i25": i25_pos}
    )
    assert st_ok == "verified"
    assert val_ok == Decimal(12)

    i25_zero = _mk_fact(
        fact_id="i25",
        period="FY2025",
        period_end_date=date(2025, 12, 31),
        value=Decimal(0),
    )
    st_bad, _, _ = _run_verify(
        "ratio(c25,average(i24,i25))", {"c25": cogs, "i24": i24_zero, "i25": i25_zero}
    )
    assert st_bad == "insufficient_evidence"


def test_inventory_turnover_rejects_ambiguous_dash_zero():
    cogs = _mk_fact(
        fact_id="c25",
        metric_normalized="cost_of_revenue",
        statement="income",
        section="Income",
        period="FY2025",
        period_type="duration",
        period_start_date=date(2025, 1, 1),
        period_end_date=date(2025, 12, 31),
        value=Decimal(600),
    )
    i24_dash = _mk_fact(
        fact_id="i24",
        period="FY2024",
        period_end_date=date(2024, 12, 31),
        value=Decimal(0),
        raw_text="—",
    )
    i25 = _mk_fact(
        fact_id="i25",
        period="FY2025",
        period_end_date=date(2025, 12, 31),
        value=Decimal(100),
    )
    st, _, _ = _run_verify(
        "ratio(c25,average(i24,i25))", {"c25": cogs, "i24": i24_dash, "i25": i25}
    )
    assert st == "insufficient_evidence"


# --- Section 3 & 6: Narrowly scoped ROA margin verification & plausibility ---


def test_roa_accepts_positive_zero_negative_and_above_100_without_spurious_warning():
    ta24 = _mk_fact(
        fact_id="tp",
        metric_normalized="total_assets",
        section="Assets",
        period="FY2024",
        period_end_date=date(2024, 12, 31),
        value=Decimal(1000),
    )
    ta25 = _mk_fact(
        fact_id="tc",
        metric_normalized="total_assets",
        section="Assets",
        period="FY2025",
        period_end_date=date(2025, 12, 31),
        value=Decimal(1000),
    )
    for ni_val, expected_roa in (
        (Decimal(120), Decimal("12.00")),
        (Decimal(0), Decimal("0.00")),
        (Decimal(-50), Decimal("-5.00")),
        (Decimal(1500), Decimal("150.00")),
    ):
        ni = _mk_fact(
            fact_id="ni",
            metric_normalized="net_income",
            statement="income",
            section="Income",
            period="FY2025",
            period_type="duration",
            period_start_date=date(2025, 1, 1),
            period_end_date=date(2025, 12, 31),
            value=ni_val,
        )
        facts = {"ni": ni, "tp": ta24, "tc": ta25}
        st, val, checks = _run_verify("margin(ni,average(tp,tc))", facts)
        assert st == "verified", (ni_val, checks)
        assert val == expected_roa
        _, _, warnings = recompute_steps(parse("margin(ni,average(tp,tc))"), facts)
        assert warnings == []


def test_unrelated_margin_still_emits_plausibility_warning_and_rejects_cross_period():
    rev = _mk_fact(
        fact_id="r",
        metric_normalized="revenue",
        statement="income",
        section="Income",
        period="FY2025",
        period_type="duration",
        period_start_date=date(2025, 1, 1),
        period_end_date=date(2025, 12, 31),
        value=Decimal(1000),
    )
    ni_neg = _mk_fact(
        fact_id="n",
        metric_normalized="net_income",
        statement="income",
        section="Income",
        period="FY2025",
        period_type="duration",
        period_start_date=date(2025, 1, 1),
        period_end_date=date(2025, 12, 31),
        value=Decimal(-50),
    )
    _, _, warnings = recompute_steps(parse("margin(n,r)"), {"n": ni_neg, "r": rev})
    assert "Margin outside 0–100%." in warnings

    # Unrelated margin(revenue, average(inventory_prev, inventory_cur)) MUST remain rejected
    i24 = _mk_fact(
        fact_id="ip",
        period="FY2024",
        period_end_date=date(2024, 12, 31),
        value=Decimal(100),
    )
    i25 = _mk_fact(
        fact_id="ic",
        period="FY2025",
        period_end_date=date(2025, 12, 31),
        value=Decimal(100),
    )
    al = annual_stock_flow(
        parse("margin(r,average(ip,ic))"), {"r": rev, "ip": i24, "ic": i25}
    )
    assert al.applicable is False


def test_roa_rejects_negative_total_assets_and_temporal_gaps():
    ni = _mk_fact(
        fact_id="ni",
        metric_normalized="net_income",
        statement="income",
        section="Income",
        period="FY2025",
        period_type="duration",
        period_start_date=date(2025, 1, 1),
        period_end_date=date(2025, 12, 31),
        value=Decimal(100),
    )
    # Negative opening total assets
    ta_neg = _mk_fact(
        fact_id="tp",
        metric_normalized="total_assets",
        section="Assets",
        period="FY2024",
        period_end_date=date(2024, 12, 31),
        value=Decimal(-100),
    )
    ta_pos = _mk_fact(
        fact_id="tc",
        metric_normalized="total_assets",
        section="Assets",
        period="FY2025",
        period_end_date=date(2025, 12, 31),
        value=Decimal(1000),
    )
    st_neg, _, _ = _run_verify(
        "margin(ni,average(tp,tc))", {"ni": ni, "tp": ta_neg, "tc": ta_pos}
    )
    assert st_neg == "insufficient_evidence"

    # Synthetic 549-day gap pattern (NOT Team 2's original payload)
    ta_18m = _mk_fact(
        fact_id="tp",
        metric_normalized="total_assets",
        section="Assets",
        period="FY2024",
        period_end_date=date(2024, 6, 30),
        value=Decimal(1000),
    )
    st_18m, _, _ = _run_verify(
        "margin(ni,average(tp,tc))", {"ni": ni, "tp": ta_18m, "tc": ta_pos}
    )
    assert st_18m == "insufficient_evidence"


@pytest.mark.parametrize(
    "label,prev_end,cur_end,flow_start,flow_end,expected",
    [
        (
            "std_annual",
            date(2024, 12, 31),
            date(2025, 12, 31),
            date(2025, 1, 1),
            date(2025, 12, 31),
            True,
        ),
        (
            "52_week",
            date(2024, 12, 28),
            date(2025, 12, 27),
            date(2024, 12, 29),
            date(2025, 12, 27),
            True,
        ),
        (
            "53_week",
            date(2023, 12, 30),
            date(2025, 1, 4),
            date(2023, 12, 31),
            date(2025, 1, 4),
            True,
        ),
        (
            "non_calendar",
            date(2024, 9, 30),
            date(2025, 9, 30),
            date(2024, 10, 1),
            date(2025, 9, 30),
            True,
        ),
        (
            "6m_gap",
            date(2025, 6, 30),
            date(2025, 12, 31),
            date(2025, 1, 1),
            date(2025, 12, 31),
            False,
        ),
        (
            "18m_gap",
            date(2024, 6, 30),
            date(2025, 12, 31),
            date(2025, 1, 1),
            date(2025, 12, 31),
            False,
        ),
        (
            "misaligned_start",
            date(2024, 12, 31),
            date(2025, 12, 31),
            date(2025, 1, 2),
            date(2025, 12, 31),
            False,
        ),
        (
            "quarterly_num",
            date(2024, 12, 31),
            date(2025, 12, 31),
            date(2025, 10, 1),
            date(2025, 12, 31),
            False,
        ),
        (
            "dup_dates",
            date(2025, 12, 31),
            date(2025, 12, 31),
            date(2025, 1, 1),
            date(2025, 12, 31),
            False,
        ),
        (
            "missing_prev",
            None,
            date(2025, 12, 31),
            date(2025, 1, 1),
            date(2025, 12, 31),
            False,
        ),
    ],
)
def test_roa_temporal_continuity_matrix(
    label, prev_end, cur_end, flow_start, flow_end, expected
):
    ni = _mk_fact(
        fact_id="ni",
        metric_normalized="net_income",
        statement="income",
        section="Income",
        period="FY2025",
        period_type="duration",
        period_start_date=flow_start,
        period_end_date=flow_end,
        value=Decimal(100),
    )
    tp = _mk_fact(
        fact_id="tp",
        metric_normalized="total_assets",
        section="Assets",
        period="FY2024",
        period_end_date=prev_end,
        value=Decimal(1000),
    )
    tc = _mk_fact(
        fact_id="tc",
        metric_normalized="total_assets",
        section="Assets",
        period="FY2025",
        period_end_date=cur_end,
        value=Decimal(1200),
    )
    st, _, _ = _run_verify("margin(ni,average(tp,tc))", {"ni": ni, "tp": tp, "tc": tc})
    assert (st == "verified") is expected, label


def test_roa_and_inventory_turnover_reject_wrong_operands_and_roles():
    ni = _mk_fact(
        fact_id="ni",
        metric_normalized="net_income",
        statement="income",
        section="Income",
        period="FY2025",
        period_type="duration",
        period_start_date=date(2025, 1, 1),
        period_end_date=date(2025, 12, 31),
        value=Decimal(100),
    )
    ca_p = _mk_fact(
        fact_id="tp",
        metric_normalized="current_assets",
        section="Assets",
        period="FY2024",
        period_end_date=date(2024, 12, 31),
        value=Decimal(500),
    )
    ca_c = _mk_fact(
        fact_id="tc",
        metric_normalized="current_assets",
        section="Assets",
        period="FY2025",
        period_end_date=date(2025, 12, 31),
        value=Decimal(600),
    )
    # Current assets substituted for total assets MUST NOT be accepted as ROA margin
    st_ca, _, _ = _run_verify(
        "margin(ni,average(tp,tc))", {"ni": ni, "tp": ca_p, "tc": ca_c}
    )
    assert st_ca == "insufficient_evidence"

    # Reversed numerator/denominator roles MUST NOT be accepted as ROA margin
    ta_p = _mk_fact(
        fact_id="tp",
        metric_normalized="total_assets",
        section="Assets",
        period="FY2024",
        period_end_date=date(2024, 12, 31),
        value=Decimal(1000),
    )
    ta_c = _mk_fact(
        fact_id="tc",
        metric_normalized="total_assets",
        section="Assets",
        period="FY2025",
        period_end_date=date(2025, 12, 31),
        value=Decimal(1200),
    )
    st_rev, _, _ = _run_verify(
        "margin(average(tp,tc),ni)", {"ni": ni, "tp": ta_p, "tc": ta_c}
    )
    assert st_rev == "insufficient_evidence"
