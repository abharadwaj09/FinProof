"""Permanent regression & adversarial tests for annual inventory turnover and ROA.

Uses deterministic in-memory facts with exact Decimal arithmetic and runs the
independent question_check() verifier alongside RuleParser, resolve(), and evaluator.
Fixed-asset turnover is intentionally deferred and tested to remain unsupported.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.calculation_engine import evaluator
from app.calculation_engine.parser import parse as parse_program
from app.config import calculation_depth
from app.question_parser.multihop import (
    AVERAGE_BALANCE_RATIO_FAMILIES,
    DETERMINISTIC_FORMULA_FAMILIES,
    normalize_ratio_slash,
)
from app.question_parser.rules import Catalog, RuleParser
from app.resolution import resolve
from app.verification.question import question_check


def _fact(
    fact_id: str,
    metric_normalized: str | None,
    metric_raw: str,
    period: str,
    value: str,
    *,
    statement: str = "income",
    scale: int = 1_000_000,
    currency: str | None = "USD",
    fact_type: str = "monetary",
    scope: str = "consolidated",
    reporting_basis: str = "US GAAP",
    restated: bool = False,
    company: str = "Acme Corp.",
    document_id: str = "doc-1",
    period_end_date: date | None = None,
    period_start_date: date | None = None,
    period_type: str | None = None,
    raw_text: str | None = None,
):
    if period_end_date is None and period.startswith("FY") and period[2:].isdigit():
        period_end_date = date(int(period[2:]), 12, 31)
    if period_type is None:
        period_type = "duration" if statement in {"income", "cash_flow"} else "instant"
    return SimpleNamespace(
        fact_id=fact_id,
        document_id=document_id,
        company=company,
        statement=statement,
        section="",
        metric_raw=metric_raw,
        metric_normalized=metric_normalized,
        period=period,
        period_end_date=period_end_date,
        period_start_date=period_start_date,
        period_type=period_type,
        value=Decimal(value),
        raw_text=value if raw_text is None else raw_text,
        scale=scale,
        currency=currency,
        fact_type=fact_type,
        scope=scope,
        reporting_basis=reporting_basis,
        restated=restated,
        qualifiers={},
    )


def _base_rows():
    # Nontrivial unequal opening/closing balances so closing-only substitution
    # produces a visibly different answer:
    #   Inventory turnover = 750 / ((100 + 200) / 2) = 750 / 150 = 5
    #     (closing-only would be 750 / 200 = 3.75)
    #   ROA = 180 / ((1200 + 1800) / 2) * 100 = 180 / 1500 * 100 = 12%
    #     (closing-only would be 180 / 1800 * 100 = 10%)
    return [
        _fact("f_rev_25", "revenue", "Total net sales", "FY2025", "1000"),
        _fact("f_rev_24", "revenue", "Total net sales", "FY2024", "800"),
        _fact("f_cogs_25", "cost_of_revenue", "Cost of goods sold", "FY2025", "750"),
        _fact("f_oi_25", "operating_income", "Operating income", "FY2025", "250"),
        _fact("f_oi_24", "operating_income", "Operating income", "FY2024", "160"),
        _fact("f_ni_25", "net_income", "Net income", "FY2025", "180"),
        _fact(
            "f_inv_24", "inventory", "Inventories", "FY2024", "100", statement="balance"
        ),
        _fact(
            "f_inv_25", "inventory", "Inventories", "FY2025", "200", statement="balance"
        ),
        _fact(
            "f_ppe_24",
            "ppe",
            "Property, plant and equipment, net",
            "FY2024",
            "450",
            statement="balance",
        ),
        _fact(
            "f_ppe_25",
            "ppe",
            "Property, plant and equipment, net",
            "FY2025",
            "550",
            statement="balance",
        ),
        _fact(
            "f_ta_24",
            "total_assets",
            "Total assets",
            "FY2024",
            "1200",
            statement="balance",
        ),
        _fact(
            "f_ta_25",
            "total_assets",
            "Total assets",
            "FY2025",
            "1800",
            statement="balance",
        ),
    ]


def _run(question: str, rows, company: str = "Acme Corp."):
    catalog = Catalog(
        tuple(sorted({r.metric_normalized for r in rows if r.metric_normalized})),
        tuple(sorted({r.period for r in rows if r.period}, reverse=True)),
    )
    parsed = RuleParser().parse(question, catalog)
    plan = resolve(question, parsed, rows, company)
    if plan.clarification:
        return parsed, plan, None, None
    fmap = {r.fact_id: r for r in rows}
    tree = parse_program(plan.formula, calculation_depth())
    res = evaluator.evaluate(tree, fmap)
    chk = question_check(question, company, rows, plan.ids, plan.formula)
    return parsed, plan, res, chk


# ---------------------------------------------------------------------------
# Registry & deferral checks
# ---------------------------------------------------------------------------


def test_registry_contains_only_approved_average_balance_families():
    assert AVERAGE_BALANCE_RATIO_FAMILIES == frozenset(
        {"inventory_turnover", "return_on_assets"}
    )
    assert "fixed_asset_turnover" not in AVERAGE_BALANCE_RATIO_FAMILIES
    assert "fixed_asset_turnover" not in DETERMINISTIC_FORMULA_FAMILIES
    assert {"inventory_turnover", "return_on_assets"} <= DETERMINISTIC_FORMULA_FAMILIES


def test_fixed_asset_turnover_and_gross_net_ppe_remain_refused():
    rows = [r for r in _base_rows() if r.metric_normalized != "ppe"] + [
        _fact(
            "f_ppe_24",
            "ppe",
            "PP&E, gross of accumulated depreciation, net of write-downs",
            "FY2024",
            "450",
            statement="balance",
        ),
        _fact(
            "f_ppe_25",
            "ppe",
            "PP&E, gross of accumulated depreciation, net of write-downs",
            "FY2025",
            "550",
            statement="balance",
        ),
    ]
    _, plan, res, chk = _run(
        "What is Acme Corp.'s FY2025 fixed asset turnover ratio, defined as revenue divided by average net PP&E?",
        rows,
    )
    assert plan.clarification is not None
    assert res is None and chk is None


def test_normalize_ratio_slash_preserves_unrelated_slashes():
    q_date = "What was Acme Corp.'s revenue for 2024/2025 and R&D / SG&A?"
    assert normalize_ratio_slash(q_date) == q_date

    q_inv = "What was Acme Corp.'s FY2025 inventory turnover (COGS / average inventory) for 2024/2025?"
    normed = normalize_ratio_slash(q_inv)
    assert "COGS divided by average inventory" in normed
    assert "2024/2025" in normed


# ---------------------------------------------------------------------------
# Positive cases
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "question",
    [
        "What was Acme Corp.'s inventory turnover in FY2025?",
        "What was Acme Corp.'s FY2025 inventory turnover ratio, defined as COGS divided by average inventory?",
        "What was Acme Corp.'s inventory turnover in FY2025 (cost of revenue / average inventory)?",
        "Using the income statement and balance sheet, what was Acme Corp.'s inventory turnover in FY2025?",
    ],
)
def test_inventory_turnover_positive(question: str):
    parsed, plan, res, chk = _run(question, _base_rows())
    assert parsed.family == "inventory_turnover"
    assert plan.clarification is None
    assert isinstance(res, evaluator.Result)
    assert res.value == Decimal(5)
    assert res.unit == "ratio"
    assert chk is not None and chk.passed


def test_inventory_turnover_compatible_mixed_scales():
    rows = [
        _fact(
            "f_cogs_25",
            "cost_of_revenue",
            "Cost of goods sold",
            "FY2025",
            "750",
            scale=1_000_000,
        ),
        _fact(
            "f_inv_24",
            "inventory",
            "Inventories",
            "FY2024",
            "100000",
            statement="balance",
            scale=1_000,
        ),
        _fact(
            "f_inv_25",
            "inventory",
            "Inventories",
            "FY2025",
            "200",
            statement="balance",
            scale=1_000_000,
        ),
    ]
    _, plan, res, chk = _run(
        "What was Acme Corp.'s inventory turnover in FY2025?", rows
    )
    assert plan.clarification is None
    assert res.value == Decimal(5)
    assert res.unit == "ratio"
    assert chk.passed


def test_inventory_turnover_explicit_zero_opening_inventory_allowed():
    rows = [
        _fact("f_cogs_25", "cost_of_revenue", "Cost of goods sold", "FY2025", "600"),
        _fact(
            "f_inv_24",
            "inventory",
            "Inventories",
            "FY2024",
            "0",
            statement="balance",
            raw_text="0",
        ),
        _fact(
            "f_inv_25",
            "inventory",
            "Inventories",
            "FY2025",
            "200",
            statement="balance",
            raw_text="200",
        ),
    ]
    _, plan, res, chk = _run(
        "What was Acme Corp.'s inventory turnover in FY2025?", rows
    )
    assert plan.clarification is None
    assert res.value == Decimal(6)
    assert res.unit == "ratio"
    assert chk.passed


@pytest.mark.parametrize(
    "question",
    [
        "What is Acme Corp.'s FY2025 return on assets, defined as net income divided by average total assets?",
        "What is Acme Corp.'s FY2025 return on assets (net income / average total assets)? Express as a percentage.",
        "From the income statement and balance sheet, what is Acme Corp.'s FY2025 return on total assets, defined as net profit over average total assets?",
    ],
)
def test_roa_positive(question: str):
    parsed, plan, res, chk = _run(question, _base_rows())
    assert parsed.family == "return_on_assets"
    assert plan.clarification is None
    assert isinstance(res, evaluator.Result)
    assert res.value == Decimal(12)
    assert res.unit == "%"
    assert chk is not None and chk.passed


def test_roa_legitimate_negative_net_income():
    rows = [r for r in _base_rows() if r.fact_id != "f_ni_25"] + [
        _fact("f_ni_25", "net_income", "Net loss", "FY2025", "-150")
    ]
    _, plan, res, chk = _run(
        "What is Acme Corp.'s FY2025 return on assets, defined as net income divided by average total assets?",
        rows,
    )
    assert plan.clarification is None
    assert res.value == Decimal(-10)
    assert res.unit == "%"
    assert chk.passed


# ---------------------------------------------------------------------------
# Fiscal-period continuity tests (ordinary, leap, 52-week, 53-week, invalid)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "open_end,close_end,flow_start,label",
    [
        (date(2024, 12, 31), date(2025, 12, 31), date(2025, 1, 1), "ordinary_365"),
        (date(2023, 12, 31), date(2024, 12, 31), date(2024, 1, 1), "leap_366"),
        (date(2024, 12, 29), date(2025, 12, 28), date(2024, 12, 30), "52_week_364"),
        (date(2024, 12, 29), date(2026, 1, 4), date(2024, 12, 30), "53_week_371"),
    ],
)
def test_valid_annual_fiscal_period_lengths(open_end, close_end, flow_start, label):
    prior = f"FY{close_end.year - 1}"
    curr = f"FY{close_end.year}"
    if label == "53_week_371":
        prior, curr = "FY2024", "FY2025"
    rows = [
        _fact(
            "f_cogs",
            "cost_of_revenue",
            "Cost of goods sold",
            curr,
            "750",
            period_start_date=flow_start,
            period_end_date=close_end,
        ),
        _fact(
            "f_inv_open",
            "inventory",
            "Inventories",
            prior,
            "100",
            statement="balance",
            period_end_date=open_end,
        ),
        _fact(
            "f_inv_close",
            "inventory",
            "Inventories",
            curr,
            "200",
            statement="balance",
            period_end_date=close_end,
        ),
    ]
    _, plan, res, chk = _run(
        f"What was Acme Corp.'s inventory turnover in {curr}?", rows
    )
    assert plan.clarification is None, f"{label}: {plan.clarification}"
    assert res.value == Decimal(5)
    assert chk.passed


@pytest.mark.parametrize(
    "open_end,close_end,reason_tag",
    [
        (date(2024, 6, 30), date(2025, 12, 31), "18_month_gap"),
        (date(2025, 6, 30), date(2025, 12, 31), "6_month_gap"),
        (date(2025, 12, 31), date(2024, 12, 31), "reversed_dates"),
        (date(2025, 12, 31), date(2025, 12, 31), "identical_dates"),
    ],
)
def test_invalid_balance_date_gaps_refused(open_end, close_end, reason_tag):
    rows = [
        _fact(
            "f_cogs",
            "cost_of_revenue",
            "Cost of goods sold",
            "FY2025",
            "750",
            period_end_date=close_end,
        ),
        _fact(
            "f_inv_open",
            "inventory",
            "Inventories",
            "FY2024",
            "100",
            statement="balance",
            period_end_date=open_end,
        ),
        _fact(
            "f_inv_close",
            "inventory",
            "Inventories",
            "FY2025",
            "200",
            statement="balance",
            period_end_date=close_end,
        ),
    ]
    _, plan, res, chk = _run(
        "What was Acme Corp.'s inventory turnover in FY2025?", rows
    )
    assert plan.clarification is not None, f"{reason_tag} should have been refused"
    assert res is None and chk is None


def test_missing_period_end_date_refused():
    inv_open = _fact(
        "f_inv_open", "inventory", "Inventories", "FY2024", "100", statement="balance"
    )
    inv_open.period_end_date = None
    rows = [
        _fact("f_cogs", "cost_of_revenue", "Cost of goods sold", "FY2025", "750"),
        inv_open,
        _fact(
            "f_inv_close",
            "inventory",
            "Inventories",
            "FY2025",
            "200",
            statement="balance",
        ),
    ]
    _, plan, _, _ = _run("What was Acme Corp.'s inventory turnover in FY2025?", rows)
    assert plan.clarification is not None


def test_nonconsecutive_fiscal_years_refused():
    rows = [
        _fact("f_cogs", "cost_of_revenue", "Cost of goods sold", "FY2025", "750"),
        _fact(
            "f_inv_open",
            "inventory",
            "Inventories",
            "FY2023",
            "100",
            statement="balance",
        ),
        _fact(
            "f_inv_close",
            "inventory",
            "Inventories",
            "FY2025",
            "200",
            statement="balance",
        ),
    ]
    _, plan, _, _ = _run("What was Acme Corp.'s inventory turnover in FY2025?", rows)
    assert plan.clarification is not None


# ---------------------------------------------------------------------------
# Balance, denominator, metadata & unit adversarial cases
# ---------------------------------------------------------------------------


def test_ambiguous_dash_opening_inventory_refused():
    rows = [
        _fact("f_cogs", "cost_of_revenue", "Cost of goods sold", "FY2025", "600"),
        _fact(
            "f_inv_24",
            "inventory",
            "Inventories",
            "FY2024",
            "0",
            statement="balance",
            raw_text="—",
        ),
        _fact(
            "f_inv_25",
            "inventory",
            "Inventories",
            "FY2025",
            "200",
            statement="balance",
            raw_text="200",
        ),
    ]
    _, plan, _, _ = _run("What was Acme Corp.'s inventory turnover in FY2025?", rows)
    assert plan.clarification is not None
    assert "dash" in plan.clarification.lower()


@pytest.mark.parametrize(
    "rows_mod",
    [
        lambda rs: [r for r in rs if r.fact_id != "f_inv_24"],
        lambda rs: [r for r in rs if r.fact_id != "f_inv_25"],
        lambda rs: [r for r in rs if r.fact_id != "f_cogs_25"],
        lambda rs: [
            _fact(
                r.fact_id,
                r.metric_normalized,
                r.metric_raw,
                r.period,
                "0" if r.metric_normalized == "inventory" else str(r.value),
                statement=r.statement,
            )
            for r in rs
        ],
        lambda rs: [
            _fact(
                r.fact_id,
                r.metric_normalized,
                r.metric_raw,
                r.period,
                "-50" if r.fact_id == "f_inv_24" else str(r.value),
                statement=r.statement,
            )
            for r in rs
        ],
        lambda rs: [
            _fact(
                r.fact_id,
                r.metric_normalized,
                r.metric_raw,
                r.period,
                str(r.value),
                statement=r.statement,
                currency=("EUR" if r.fact_id == "f_inv_24" else r.currency),
            )
            for r in rs
        ],
        lambda rs: [
            _fact(
                r.fact_id,
                r.metric_normalized,
                r.metric_raw,
                r.period,
                str(r.value),
                statement=r.statement,
                reporting_basis=(
                    "IFRS" if r.fact_id == "f_inv_24" else r.reporting_basis
                ),
            )
            for r in rs
        ],
        lambda rs: [
            _fact(
                r.fact_id,
                r.metric_normalized,
                r.metric_raw,
                r.period,
                str(r.value),
                statement=r.statement,
                scope=("segment" if r.fact_id == "f_inv_24" else r.scope),
            )
            for r in rs
        ],
        lambda rs: (
            rs
            + [
                _fact(
                    "f_inv_25_dup",
                    "inventory",
                    "Inventories",
                    "FY2025",
                    "205",
                    statement="balance",
                )
            ]
        ),
    ],
)
def test_inventory_turnover_adversarial_data_refused(rows_mod):
    _, plan, res, _ = _run(
        "What was Acme Corp.'s inventory turnover in FY2025?",
        rows_mod(_base_rows()),
    )
    assert plan.clarification is not None
    assert res is None


@pytest.mark.parametrize(
    "question",
    [
        "What was Acme Corp.'s inventory turnover in FY2025? Answer in units of percent.",
        "What was Acme Corp.'s inventory turnover in FY2025? Answer in units of percents.",
        "What was Acme Corp.'s inventory turnover in FY2025 as a percentage?",
        "What was Acme Corp.'s inventory turnover in FY2025? Answer in %.",
        "What was Acme Corp.'s inventory turnover in days for FY2025?",
        "What was Acme Corp.'s inventory turnover in FY2025 in USD millions?",
        "What was Acme Corp.'s FY2025 inventory turnover using closing inventory?",
        "What was Acme Corp.'s FY2025 inventory turnover defined as revenue divided by average inventory?",
        "What was Acme Corp.'s Q4 FY2025 inventory turnover?",
        "What was Acme Corp.'s return on assets in FY2025?",
        "What is Acme Corp.'s FY2025 return on assets, defined as operating income divided by average total assets?",
        "What is Acme Corp.'s FY2025 return on assets, defined as net income divided by average total assets, as a ratio?",
        "What is Acme Corp.'s FY2025 return on assets, defined as net income divided by average total assets? Answer in USD millions.",
    ],
)
def test_adversarial_intent_and_unit_questions_refused_at_parse(question: str):
    parsed, plan, res, _ = _run(question, _base_rows())
    assert parsed.reason is not None or plan.clarification is not None
    assert res is None


def test_nonzero_percentage_point_diff_vs_relative_percent_change():
    # Operating margin FY2025 = 250 / 1000 = 25.0%
    # Operating margin FY2024 = 160 / 800  = 20.0%
    # Percentage-point diff = +5.0 pp (relative % change would be +25.0% — NOT equal!)
    _, plan, res, chk = _run(
        "What was the percentage-point difference in Acme Corp.'s operating margin from FY2024 to FY2025?",
        _base_rows(),
    )
    assert plan.clarification is None
    assert res.value == Decimal(5)
    assert res.unit == "pp"
    assert chk.passed
