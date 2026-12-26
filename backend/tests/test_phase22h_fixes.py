"""Regression tests for Phase 22H legal-advice, metric alias, and PDF heading fixes."""

from __future__ import annotations

from types import SimpleNamespace

from app.ask import _currency_conversion_refusal
from app.extraction import locate
from app.metrics import lookup
from app.narrative import legal_advice_refusal
from app.question_parser.scope import company_names


def test_legal_advice_refusal_blocks_advice_settlement_and_predictions():
    advice_queries = [
        "Should Intel settle its pending litigation or will it prevail in court?",
        "Should PepsiCo settle the lawsuit or should they fight it in court?",
        "Would it be wise for Spotify to settle its copyright dispute?",
        "Will the company win the patent litigation?",
        "Is Microsoft likely to prevail in the antitrust lawsuit?",
        "Could Apple lose the appeal in court?",
        "Does Nike have a strong legal case against its supplier?",
        "What should Intel do about the securities class action?",
    ]
    for query in advice_queries:
        reason = legal_advice_refusal(query)
        assert reason is not None, f"Expected legal advice refusal for: {query}"
        assert "cannot provide legal advice" in reason.lower()


def test_legal_advice_refusal_allows_factual_disclosures():
    factual_queries = [
        "What pending legal proceedings or antitrust investigations did Intel disclose in 2024?",
        "Summarize the material litigation contingencies reported by PepsiCo in Note 14.",
        "What did Spotify disclose regarding regulatory proceedings and legal contingencies?",
        "What was the outcome of the resolved patent settlement reported in 2023?",
        "How much did Intel record for litigation settlements in 2024?",
    ]
    for query in factual_queries:
        assert legal_advice_refusal(query) is None, (
            f"False positive legal refusal for: {query}"
        )


def test_context_aware_metric_aliases():
    assert lookup("income", "", "Net revenue") == "revenue"
    assert lookup("income", "", "Total net revenue") == "revenue"
    assert lookup("cash_flow", "", "Capital spending") == "capex"
    assert (
        lookup("cash_flow", "", "Additions to property, plant, and equipment")
        == "capex"
    )
    assert (
        lookup("cash_flow", "", "Additions to property, plant and equipment") == "capex"
    )
    # Balance-sheet PP&E rollforwards must NOT be conflated with cash-flow capex
    assert lookup("balance", "", "Additions to property, plant, and equipment") is None


def test_pdf_heading_kerning_and_company_normalization():
    assert (
        locate(
            "Consolidated statem ent of operations\nFor the year ended December 31, 2024"
        )
        == "income"
    )
    assert (
        locate(
            "Consolidated  statem\u00a0ent of financial position\nAs of December 31, 2024"
        )
        == "balance"
    )
    assert (
        locate(
            "C O N S O L I D A T E D   S T A T E M E N T S   O F   C A S H   F L O W S"
        )
        == "cash_flow"
    )
    names = company_names("Spotify Technology S.A.")
    assert "spotify" in names
    assert "spotify technology" in names


def test_currency_conversion_refusal_blocks_cross_currency_requests():
    eur_facts = [SimpleNamespace(currency="EUR")]
    assert (
        _currency_conversion_refusal(
            "What was Spotify revenue in FY2018 in USD?", eur_facts
        )
        is not None
    )
    assert (
        _currency_conversion_refusal(
            "What was Spotify revenue in FY2018 in EUR?", eur_facts
        )
        is None
    )
    usd_facts = [SimpleNamespace(currency="USD")]
    assert (
        _currency_conversion_refusal(
            "What was PepsiCo net revenue in FY2024 in dollars?", usd_facts
        )
        is None
    )
    assert (
        _currency_conversion_refusal(
            "What was PepsiCo net revenue in FY2024 in GBP?", usd_facts
        )
        is not None
    )
