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
