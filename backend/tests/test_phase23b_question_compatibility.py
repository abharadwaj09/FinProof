from app.question_parser.disclosure_plan import is_disclosure_question
from app.question_parser.scope import scope_problem


def test_financial_prompt_boilerplate_and_parenthetical_former_name_are_ignored():
    question = (
        "Considering the data in the balance sheet, what is Block's "
        "(formerly known as Square) FY2016 working capital ratio? "
        "Define working capital ratio as total current assets divided by "
        "total current liabilities. Round your answer to two decimal places."
    )

    assert scope_problem(question, "Block, Inc.") is None


def test_financial_analyst_perspective_boilerplate_is_not_an_unknown_entity():
    question = (
        "What is the FY2019 - FY2020 total revenue growth rate for Block? "
        "Answer in units of percents and round to one decimal place. "
        "Approach the question by assuming the standpoint of an investment "
        "banking analyst who only has access to the statement of income."
    )

    assert scope_problem(question, "Block, Inc.") is None


def test_former_name_is_not_accepted_without_current_company_reference():
    assert (
        scope_problem("What was Square's revenue in FY2016?", "Block, Inc.") is not None
    )


def test_wrong_issuer_is_still_rejected_with_boilerplate():
    assert (
        scope_problem(
            "Considering the data, what was Coca-Cola revenue in FY2024? "
            "Round your answer to two decimal places.",
            "PepsiCo, Inc.",
        )
        is not None
    )


def test_historical_registrant_alias_matches_only_with_explicit_rename_context():
    assert (
        scope_problem(
            "What was Block's (formerly known as Square) revenue in FY2020?",
            "Square, Inc.",
        )
        is None
    )


def test_single_metric_pronoun_comparison_has_an_unambiguous_antecedent():
    question = (
        "What was Apple's total net sales in 2026, and how did it compare with 2025?"
    )
    assert scope_problem(question, "Apple Inc.") is None


def test_pronoun_is_not_resolved_when_multiple_metric_antecedents_exist():
    question = (
        "What were Apple's total net sales and operating income in 2026, "
        "and how did it compare with 2025?"
    )
    assert scope_problem(question, "Apple Inc.") is not None


def test_wrong_issuer_is_not_hidden_by_a_resolved_pronoun():
    question = (
        "What was Apple's total net sales in 2026, and how did it compare "
        "with Microsoft's in 2025?"
    )
    assert scope_problem(question, "Apple Inc.") is not None


def test_percentage_change_is_not_misrouted_to_component_footnotes():
    question = (
        "What was the year-over-year percentage change in total net sales "
        "from FY2025 to FY2026?"
    )
    assert not is_disclosure_question(question)


def test_component_percentage_share_still_uses_disclosure_planning():
    question = "What percentage of total net sales came from iPhone in FY2026?"
    assert is_disclosure_question(question)


def test_generic_expense_share_is_not_misrouted_to_component_disclosures():
    question = (
        "What were R&D plus SG&A expenses as a percentage of revenue in FY2026?"
    )
    assert not is_disclosure_question(question)
