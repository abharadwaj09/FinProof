"""Regression tests for Phase 22L generalized entity resolution and data-grounded answer-type safety."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

from app.narrative import (
    is_explicit_narrative_request,
    matches_extracted_numeric_label,
    requests_numerical_value,
)
from app.question_parser.scope import leading_brand_alias, scope_problem


def test_leading_brand_alias_general_rules_and_collision_guards():
    assert leading_brand_alias("Cisco Systems, Inc.") == "cisco"
    assert leading_brand_alias("Adobe Systems Incorporated") == "adobe"
    assert (
        leading_brand_alias("Oracle Corporation") is None
    )  # single word after suffix strip
    assert leading_brand_alias("Target Corporation") is None
    assert leading_brand_alias("Ford Motor Company") == "ford"
    # Generic prefixes must NOT shorten to a bare prefix
    assert leading_brand_alias("American Express Company") is None
    assert leading_brand_alias("General Electric Company") is None
    assert leading_brand_alias("The Home Depot, Inc.") is None
    assert leading_brand_alias("United Technologies Corporation") is None
    # Conjunction / preposition names must NOT shorten
    assert leading_brand_alias("Johnson & Johnson") is None
    assert leading_brand_alias("Bank of America Corporation") is None


def test_scope_problem_short_names_distinct_companies_and_ambiguity():
    # Positive: legitimate leading brand alias matches single authorized filing
    assert (
        scope_problem("What was Cisco total revenue in FY2026?", "Cisco Systems, Inc.")
        is None
    )
    # Negative: different trailing entity name still rejected
    assert (
        scope_problem(
            "What was Cisco Foods total revenue in FY2026?", "Cisco Systems, Inc."
        )
        is not None
    )
    # Negative: unrelated wrong company rejected
    assert (
        scope_problem("What were Coca-Cola net revenues in FY2024?", "PepsiCo, Inc.")
        is not None
    )
    # Negative: generic prefix rejected
    assert (
        scope_problem(
            "What was American total revenue in FY2024?", "American Express Company"
        )
        is not None
    )
    # Ambiguity: multiple peer companies sharing leading token must ask for clarification
    amb = scope_problem(
        "What was Cisco total revenue in FY2026?",
        "Cisco Systems, Inc.",
        peer_companies=["Cisco BioTech Corp"],
    )
    assert amb is not None and "ambiguous" in amb.lower()


def test_data_grounded_answer_type_safety_prevents_narrative_hijack():
    facts = [
        SimpleNamespace(
            metric_raw="Accrued litigation",
            value=Decimal(800),
            period="FY2025",
        ),
        SimpleNamespace(
            metric_raw="Environmental remediation liability",
            value=Decimal(320),
            period="FY2025",
        ),
    ]
    # Data-grounded numeric row prevents narrative routing even without keyword "accrued" in regex
    assert matches_extracted_numeric_label(
        "What was Mastercard accrued litigation in FY2025?", facts, []
    )
    assert requests_numerical_value(
        "What was Mastercard accrued litigation in FY2025?", facts, []
    )
    assert requests_numerical_value(
        "What was environmental remediation liability in FY2025?", facts, []
    )
    # Explicit narrative questions remain legitimate narrative requests
    assert is_explicit_narrative_request("Describe pending litigation and legal risks.")
    assert is_explicit_narrative_request(
        "Summarize disclosed regulatory risks and exceptions."
    )
    assert is_explicit_narrative_request(
        "What does the report say about environmental obligations?"
    )
