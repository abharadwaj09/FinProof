"""Regression tests for share-count vs monetary equity semantic guards (Task 1)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from app.diagnostics import recover_unclassified_fact
from app.question_parser.rules import Catalog, RuleParser
from app.resolution import resolve
from app.verification.question import question_check


def _mk(
    fid: str,
    *,
    metric,
    metric_raw,
    ftype,
    val,
    scale=1000,
    currency="USD",
    statement="balance",
    period="FY2026",
):
    return SimpleNamespace(
        fact_id=fid,
        document_id="d1",
        company="Apple Inc.",
        statement=statement,
        metric_normalized=metric,
        metric_raw=metric_raw,
        period=period,
        period_type="instant" if statement == "balance" else "duration",
        period_start_date=None,
        period_end_date=date(2026, 9, 26),
        value=Decimal(str(val)),
        raw_text=str(val),
        currency=currency,
        scale=scale,
        fact_type=ftype,
        scope="consolidated",
        reporting_basis="US GAAP",
        restated=False,
        section="",
    )


def _apple_rows():
    return [
        _mk(
            "cs_apic",
            metric="common_stock_and_additional_paid_in_capital",
            metric_raw="Common stock and additional paid-in capital, $0.00001 par value: 50,400,000 shares authorized; 14,532,259 and 14,773,260 shares issued and outstanding, respectively",
            ftype="monetary",
            val=104815,
            scale=1000000,
            statement="balance",
        ),
        _mk(
            "sh_basic",
            metric="shares_basic",
            metric_raw="Basic",
            ftype="count",
            val=14661935,
            scale=1000,
            statement="income",
        ),
        _mk(
            "sh_diluted",
            metric="shares_diluted",
            metric_raw="Diluted",
            ftype="count",
            val=14720306,
            scale=1000,
            statement="income",
        ),
        _mk(
            "eps_basic",
            metric="eps_basic",
            metric_raw="Basic",
            ftype="per_share",
            val="9.01",
            scale=1,
            statement="income",
        ),
        _mk(
            "eps_diluted",
            metric="eps_diluted",
            metric_raw="Diluted",
            ftype="per_share",
            val="8.98",
            scale=1,
            statement="income",
        ),
    ]


def _catalog(rows):
    return Catalog(
        metrics=frozenset(r.metric_normalized for r in rows if r.metric_normalized),
        periods=tuple(sorted({r.period for r in rows}, reverse=True)),
    )


def test_1_ordinary_shares_outstanding_never_recovers_monetary_equity():
    rows = _apple_rows()
    q = "What were Apple's ordinary shares outstanding in FY2026?"
    fact, reason = recover_unclassified_fact(rows, q, "Apple Inc.")
    assert fact is None
    assert reason in {"semantically_incompatible", "absent_from_source"}


def test_2_number_of_shares_outstanding_never_recovers_monetary_or_wa_shares():
    rows = _apple_rows()
    q = "What was Apple's number of shares outstanding in FY2026?"
    fact, reason = recover_unclassified_fact(rows, q, "Apple Inc.")
    assert fact is None
    assert reason in {"semantically_incompatible", "absent_from_source"}


def test_3_weighted_average_basic_shares_resolves_count():
    rows = _apple_rows()
    q = "What were Apple's weighted-average basic shares in FY2026?"
    parsed = RuleParser().parse(q, _catalog(rows))
    plan = resolve(q, parsed, rows, "Apple Inc.")
    assert plan.clarification is None
    assert plan.ids == ("sh_basic",)
    assert question_check(q, "Apple Inc.", rows, list(plan.ids), plan.formula).passed


def test_4_weighted_average_diluted_shares_resolves_count():
    rows = _apple_rows()
    q = "What were Apple's weighted-average diluted shares in FY2026?"
    parsed = RuleParser().parse(q, _catalog(rows))
    plan = resolve(q, parsed, rows, "Apple Inc.")
    assert plan.clarification is None
    assert plan.ids == ("sh_diluted",)
    assert question_check(q, "Apple Inc.", rows, list(plan.ids), plan.formula).passed


def test_5_basic_and_diluted_eps_preserve_per_share():
    rows = _apple_rows()
    for q, expected_id in [
        ("What was Apple's basic EPS in FY2026?", "eps_basic"),
        ("What was Apple's diluted EPS in FY2026?", "eps_diluted"),
    ]:
        parsed = RuleParser().parse(q, _catalog(rows))
        plan = resolve(q, parsed, rows, "Apple Inc.")
        assert plan.clarification is None
        assert plan.ids == (expected_id,)
        assert question_check(
            q, "Apple Inc.", rows, list(plan.ids), plan.formula
        ).passed


def test_6_explicit_common_stock_and_apic_preserved():
    rows = _apple_rows()
    q = "What was Apple's common stock and additional paid-in capital in FY2026?"
    parsed = RuleParser().parse(q, _catalog(rows))
    plan = resolve(q, parsed, rows, "Apple Inc.")
    assert plan.clarification is None
    assert plan.ids == ("cs_apic",)
    assert question_check(q, "Apple Inc.", rows, list(plan.ids), plan.formula).passed


def test_7_independent_semantic_check_rejects_monetary_for_share_count():
    rows = _apple_rows()
    q = "What were Apple's ordinary shares outstanding in FY2026?"
    qc = question_check(q, "Apple Inc.", rows, ["cs_apic"], None)
    assert qc.passed is False
