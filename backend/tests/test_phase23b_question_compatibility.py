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
    question = "What were R&D plus SG&A expenses as a percentage of revenue in FY2026?"
    assert not is_disclosure_question(question)


def test_evidence_instruction_phrases_are_bounded():
    questions = [
        "Give a response to the question by relying on the details shown in the cash flow statement. What was Apple's operating cash flow in FY2026?",
        "Calculate or extract the answer from the income statement. What was Apple's revenue in FY2026?",
        "Please utilize information provided in the balance sheet. What were Apple's current liabilities in FY2026?",
        "You are an investment banker and your only resource(s) to answer the following question is/are the financial statements. What was Apple's revenue in FY2026?",
    ]
    for question in questions:
        assert scope_problem(question, "Apple Inc.") is None
        assert scope_problem(question + " for Microsoft", "Apple Inc.") is not None
        assert (
            scope_problem(question + " for the European segment", "Apple Inc.")
            is not None
        )


def test_instruction_suffixes_do_not_hide_issuer_or_segment():
    for suffix in (
        "Approach the question by assuming the standpoint of an analyst using Microsoft's income statement.",
        "Base your judgments on Microsoft's income statement.",
        "Base your judgments on the automotive segment.",
    ):
        assert (
            scope_problem("What was Apple's revenue in FY2026? " + suffix, "Apple Inc.")
            is not None
        )


def test_unverified_historical_name_is_not_ignored():
    assert (
        scope_problem(
            "What was Apple's (formerly known as Microsoft) revenue in FY2026?",
            "Apple Inc.",
        )
        is not None
    )
    assert (
        scope_problem(
            "What was Block's (formerly known as Square) (formerly known as Microsoft) revenue in FY2026?",
            "Block, Inc.",
        )
        is not None
    )


def test_fake_rename_that_matches_metric_is_not_accepted():
    assert (
        scope_problem(
            "What was Apple's (formerly known as Cash) revenue in FY2026?",
            "Apple Inc.",
        )
        is not None
    )
    assert (
        scope_problem(
            "What was Apple's (formerly known as Company) revenue in FY2026?",
            "Apple Inc.",
        )
        is not None
    )


def test_cogs_is_an_exact_cost_of_revenue_alias():
    from app.question_parser.rules import Catalog, RuleParser

    catalog = Catalog(("revenue", "cost_of_revenue"), ("FY2024",))
    question = "What was COGS in FY2024 using the income statement?"
    parsed = RuleParser().parse(question, catalog)
    assert parsed.intent == "lookup"
    assert parsed.metrics == ["cost_of_revenue"]
    assert parsed.periods == ["FY2024"]
    assert scope_problem(question, "Example Corp") is None


def test_best_buy_issuer_is_not_an_investment_instruction():
    from app.question_parser.rules import Catalog, RuleParser

    catalog = Catalog(("inventory",), ("FY2024",))
    question = "What were inventories for Best Buy in FY2024?"
    parsed = RuleParser().parse(question, catalog)
    assert parsed.intent == "lookup"
    assert parsed.metrics == ["inventory"]
    assert scope_problem(question, "Best Buy Co., Inc.") is None
    assert scope_problem(question, "Another Corp") is not None
    for advice in (
        "Should I buy Best Buy after FY2024?",
        "Recommend Best Buy stock based on FY2024 inventories",
        "What is the best buy given FY2024 inventories?",
        "What is the Best Buy given FY2024 inventories?",
        "Should I sell Best Buy based on FY2024 inventories?",
    ):
        assert RuleParser().parse(advice, catalog).intent == "unsupported"


def test_source_instruction_solution_is_bounded_not_global_scope_permission():
    question = (
        "Give a solution to the question by using the income statement. "
        "What was Adobe's FY2024 operating income?"
    )
    assert scope_problem(question, "Adobe Inc.") is None
    assert scope_problem(question, "Another Corp") is not None
    assert (
        scope_problem(
            "What was Solution segment operating income in FY2024?", "Adobe Inc."
        )
        is not None
    )


def test_bounded_source_instruction_with_state_and_base():
    assert (
        scope_problem(
            "What were inventories for Best Buy in FY2024? Base your judgments on the information provided primarily in the balance sheet.",
            "Best Buy Co., Inc.",
        )
        is None
    )
    assert (
        scope_problem(
            "What was COGS for Microsoft in FY2024? Please state answer in USD millions.",
            "Microsoft Corporation",
        )
        is None
    )
    assert (
        scope_problem(
            "What were State segment inventories in FY2024?", "Best Buy Co., Inc."
        )
        is not None
    )
    assert (
        scope_problem(
            "What were Base segment inventories in FY2024?", "Best Buy Co., Inc."
        )
        is not None
    )


def test_explicit_plural_percentage_output_selects_change_not_difference():
    from app.question_parser.rules import Catalog, RuleParser

    catalog = Catalog(("operating_income",), ("FY2024", "FY2023"))
    question = "What was the change in operating income from FY2023 to FY2024 (in units of percents)?"
    parsed = RuleParser().parse(question, catalog)
    assert parsed.operation == "percent_change"
    assert parsed.reason is None
