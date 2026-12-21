"""Synthetic regression fixtures, separate from benchmark questions."""

from types import SimpleNamespace

import pytest

from app.question_parser.rules import Catalog, RuleParser
from app.resolution import resolve
from app.verification.question import question_check

CAT = Catalog(("revenue", "net_income"), ("FY2022", "FY2021"))
COMPANY = "Acme Corp."


def fact(**changes):
    return SimpleNamespace(
        **(
            {
                "fact_id": "F",
                "company": COMPANY,
                "metric_normalized": "revenue",
                "statement": "income",
                "period": "FY2022",
                "scope": "consolidated",
            }
            | changes
        )
    )


def parse(text):
    return RuleParser().parse(text, CAT)


@pytest.mark.parametrize(
    "prompt",
    [
        "Zenith’s FY2022 sales",
        "sales for Zenith in 2022",
        "consumer division net sales FY2022",
        "FY2022 sales in Canada",
        "Acme wearable revenue in 2022",
        "AcmeCloud revenue in 2022",
        "recurring revenue 2022",
        "FY2022 sales for 東京",
    ],
)
def test_no_fallback_to_total(prompt):
    plan = resolve(prompt, parse(prompt), [fact()], COMPANY)
    assert plan.clarification and not plan.ids
    assert not question_check(prompt, COMPANY, [fact()], ("F",), None).passed


@pytest.mark.parametrize(
    "text",
    [
        "Acme's sales in 2022",
        "Total revenue FY2022",
        "Revenue for Acme Corp. in FY2022",
    ],
)
def test_supported_issuer(text):
    assert resolve(text, parse(text), [fact()], COMPANY).ids == ("F",)
    assert question_check(text, COMPANY, [fact()], ("F",), None).passed


@pytest.mark.parametrize(
    "tamper",
    [
        {"period": "FY2021"},
        {"metric_normalized": "net_income"},
        {"company": "AcmeCo"},
        {"statement": "balance"},
    ],
)
def test_verifier_rejects_wrong_resolved_cell(tamper):
    assert not question_check(
        "Acme revenue in 2022", COMPANY, [fact(**tamper)], ("F",), None
    ).passed


def test_reject_wrong_program_or_order():
    rows = [fact(), fact(fact_id="G", period="FY2021")]

    def verify(program):
        return question_check(
            "Sales growth 2022 vs 2021", COMPANY, rows, ("F", "G"), program
        ).passed

    assert verify("percent_change(F,G)")
    assert not verify("percent_change(G,F)")
    assert not verify("subtract(F,G)")
