"""Deterministic annual day metrics, explicit conventions, and end-to-end QA."""

from decimal import Decimal

import httpx
import pytest

from app.question_parser.expression import iter_leaves
from app.question_parser.llm import LLMParser
from app.question_parser.rules import Catalog, RuleParser
from app.question_parser.scope import scope_problem
from app.seed import REPORT

CATALOG = Catalog(
    ("inventory", "receivables", "payables", "cost_of_revenue", "revenue"),
    ("FY2026", "FY2025"),
)


@pytest.mark.parametrize(
    "question,family,leaves,basis",
    [
        (
            "Calculate cash conversion cycle in FY2026 using estimated purchases and a 365-day basis.",
            "cash_conversion_cycle",
            11,
            "365",
        ),
        (
            "Calculate CCC in FY2026 using COGS for DPO and a 360-day convention.",
            "cash_conversion_cycle",
            9,
            "360",
        ),
        ("Calculate DIO in FY2026", "days_inventory_outstanding", 3, "365"),
        (
            "What was days sales outstanding in FY2026?",
            "days_sales_outstanding",
            3,
            "365",
        ),
        (
            "Calculate DPO in FY2026 using estimated purchases",
            "days_payable_outstanding",
            5,
            "365",
        ),
        (
            "Calculate days payable outstanding in FY2026 using COGS",
            "days_payable_outstanding",
            3,
            "365",
        ),
    ],
)
def test_annual_days_plan(question, family, leaves, basis):
    parsed = RuleParser().parse(question, CATALOG)
    assert parsed.operation == "multi_hop" and parsed.expression is not None
    assert parsed.family == family and parsed.periods == ["FY2026", "FY2025"]
    assert len(iter_leaves(parsed.expression)) == leaves
    assert parsed.definition_note
    assert f"{basis}-day convention" in parsed.definition_note
    assert not scope_problem(question, "Example Corp")


@pytest.mark.parametrize(
    "question",
    [
        "What was CCC in FY2026?",
        "What was CCC in FY2026 using purchases?",
        "Calculate CCC in FY2026 using estimated purchases and 366 days",
        "Calculate CCC in FY2026 using estimated purchases and 365 or 360 days",
        "Calculate DPO in FY2026 using COGS and estimated purchases",
        "Calculate DSO in FY2026 using COGS",
        "Calculate DPO in FY2026 using estimated purchases and COGS",
        "Calculate days sales outstanding in FY2026 using credit sales",
        "Calculate DIO in FY2026 using product revenue",
        "Compare DIO in FY2026 and FY2025",
        "Calculate the reported DPO in FY2026 using reported purchases",
    ],
)
def test_day_formulas_refuse_ambiguous_or_unsupported_variants(question):
    parsed = RuleParser().parse(question, CATALOG)
    assert parsed.needs_clarification and parsed.reason
    assert parsed.expression is None


def test_day_formulas_preserve_scope_and_evidence_requirements():
    question = "Calculate CCC in FY2026 using estimated purchases"
    assert scope_problem(question + " for Tesla", "Example Corp")
    for catalog in (
        Catalog(CATALOG.metrics, ("FY2026",)),
        Catalog(
            ("inventory", "receivables", "cost_of_revenue", "revenue"), CATALOG.periods
        ),
    ):
        parsed = RuleParser().parse(question, catalog)
        assert parsed.needs_clarification and parsed.expression is None


def test_day_formula_and_definition_do_not_depend_on_provider(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("LLM_MODEL", "test")
    monkeypatch.setenv("LLM_API_KEY", "unused-test-key")
    parser = LLMParser()
    monkeypatch.setattr(parser, "_request", lambda *_: pytest.fail("Provider invoked"))
    question = "Calculate CCC in FY2026 using estimated purchases"
    parsed = parser.parse(question, CATALOG)
    assert parsed == RuleParser().parse(question, CATALOG)
    assert parsed.definition_note
    assert "not a reported purchases line" in parsed.definition_note


def test_apple_purchases_ccc_vertical_slice(client, monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setenv("MAX_UPLOAD_BYTES", str(REPORT.stat().st_size))
    monkeypatch.setattr(httpx, "post", lambda *a, **k: pytest.fail("Network disabled"))
    owner = {"X-Session-Id": "annual-days-owner"}
    uploaded = client.post(
        "/documents",
        headers=owner,
        files={"file": ("apple.pdf", REPORT.read_bytes(), "application/pdf")},
        data={"company": "Apple Inc."},
    )
    assert uploaded.status_code == 202
    doc = uploaded.json()["document_id"]
    question = "Calculate cash conversion cycle in FY2026 using estimated purchases"
    response = client.post(
        "/ask", headers=owner, json={"document_id": doc, "question": question}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "verified", data
    assert len(data["operands"]) == len(data["citations"]) == 8
    assert data["result"]["unit"] == "days"
    # Independently computed from the bundled annual report cells, with 34-digit
    # half-even rounding at each step, using the documented purchases estimate.
    assert Decimal(data["result"]["value"]) == Decimal(
        "-62.33226908565431664608305624542472"
    )
    assert "Cash conversion cycle for FY2026" in data["answer"]
    assert "not a reported purchases line" in data["answer"]
    assert data["python_replay_status"] == "matched"
    assert all(check["passed"] for check in data["checks"])

    refusal = client.post(
        "/ask",
        headers=owner,
        json={"document_id": doc, "question": "What was CCC in FY2026?"},
    ).json()
    assert refusal["status"] == "insufficient_evidence" and refusal["result"] is None
