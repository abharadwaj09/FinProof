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


@pytest.mark.parametrize(
    "alias",
    [
        "capital expenditures",
        "capital expenditure",
        "CAPEX",
        "payments for PP&E",
        "spending on PPE",
    ],
)
def test_capital_payment_preserves_outflow(alias):
    from decimal import Decimal

    from app.ask import explain_outflow

    text = f"Express {alias} for 2022 as positive"
    row = fact(metric_normalized="capex", statement="cash_flow", value=Decimal(-45))
    assert resolve(text, parse(text), [row], COMPANY).ids == ("F",)
    answer = explain_outflow("-45 USD", text, "lookup", [row])
    assert "-45" in answer and "outflow" in answer


@pytest.mark.parametrize(
    "phrase,op",
    [
        ("sales growth", "percent_change"),
        ("sales change", "subtract"),
        ("percentage change in sales", "percent_change"),
        ("absolute change in revenue", "subtract"),
    ],
)
def test_annual_comparison_uses_exact_previous_year(phrase, op):
    from app.ask import sentence

    text = f"{phrase} in FY2022"
    request = parse(text)
    rows = [fact(), fact(period="FY2020", fact_id="H")]
    assert not resolve(text, request, rows, COMPANY).ids
    rows.append(fact(period="FY2021", fact_id="G"))
    plan = resolve(text, request, rows, COMPANY)
    assert plan.formula == f"{op}(F,G)"
    assert question_check(text, COMPANY, rows, plan.ids, plan.formula).passed
    data = {
        "operands": [rows[0], rows[2]],
        "answer": "1%",
        "result": {"value": "1", "unit": "USD"},
    }
    assert "FY2022 compared with FY2021" in sentence(request, data, text)


def test_distinguish_components_and_missing_years():
    assert parse("sales FY2022 versus FY2020 growth").periods == ["FY2022", "FY2020"]
    assert parse("sales growth").needs_clarification
    assert parse("profit in FY2021").needs_clarification
    assert parse("services sales FY2022").metrics == ["service_revenue"]
    assert parse("product sales FY2022").metrics == ["product_revenue"]
    assert parse("sales CAGR FY2022").periods == ["FY2022"]
    assert parse("sales growth FY2022 vs FY2022").periods == ["FY2022"]


def test_ask_rechecks_a_cached_selection_before_returning_a_number(client, monkeypatch):
    from decimal import Decimal

    from sqlalchemy.orm import Session

    from app.models import Document, Fact
    from app.pipeline import session_key
    from app.resolution import Plan

    with Session(client.app.state.engine) as db:
        db.add(
            Document(
                document_id="example",
                session_hash=session_key("owner"),
                filename="test.pdf",
                company=COMPANY,
                status="ready",
            )
        )
        db.flush()
        db.add(
            Fact(
                document_id="example",
                **vars(fact()),
                metric_raw="Net sales",
                raw_text="12",
                value=Decimal(12),
                scale=1,
                currency="USD",
                fact_type="monetary",
                period_type="duration",
                reporting_basis="GAAP",
                pdf_page_index=0,
                bbox=[0, 0, 10, 10],
                extraction_method="text",
                extraction_confidence=1,
            )
        )
        db.commit()
    monkeypatch.setattr(
        client.app.state.plan_cache,
        "get_plan",
        lambda *_: (parse("revenue in 2022"), Plan(("F",)), {"cache_hit": True}),
    )
    for question in (
        "Acme sales in 2021",
        "Acme net income in 2022",
        "Northwind revenue 2022",
    ):
        response = client.post(
            "/ask",
            headers={"X-Session-Id": "owner"},
            json={"document_id": "example", "question": question},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["cache_hit"] and data["status"] == "insufficient_evidence"
        assert not data["result"] and not data["operands"] and not data["citations"]
        assert data["checks"][0]["name"] == "scope" and not data["checks"][0]["passed"]


def test_explicit_percent_unit_independently_rejects_money_formula(monkeypatch):
    question = "What was sales change in FY2022 vs FY2021 in units of percents?"
    rows = [fact(), fact(fact_id="G", period="FY2021")]
    assert question_check(
        question, COMPANY, rows, ("F", "G"), "percent_change(F,G)"
    ).passed
    assert not question_check(
        question, COMPANY, rows, ("F", "G"), "subtract(F,G)"
    ).passed

    # Simulate a parser regression: the verifier must still reject a monetary
    # difference even if a mistaken planner reports that operation.
    mistaken = parse(question).model_copy(update={"operation": "difference"})
    monkeypatch.setattr(RuleParser, "parse", lambda self, q, catalog: mistaken)
    check = question_check(question, COMPANY, rows, ("F", "G"), "subtract(F,G)")
    assert not check.passed
    assert "requested output is a percentage" in check.detail
