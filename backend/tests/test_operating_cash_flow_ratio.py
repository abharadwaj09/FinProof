"""Explicit annual cash-flow coverage ratios must be source-backed."""

from datetime import date
from decimal import Decimal, localcontext

import pytest

from app.calculation_engine.parser import parse
from app.models import Fact
from app.question_parser.expression import iter_leaves
from app.question_parser.llm import LLMParser
from app.question_parser.rules import Catalog, RuleParser
from app.question_parser.scope import scope_problem
from app.seed import REPORT
from app.verification.question import question_check
from app.verification.temporal import annual_operating_cash_flow_ratio

CATALOG = Catalog(("operating_cash_flow", "current_liabilities"), ("FY2026", "FY2025"))
BASE = "Calculate the operating cash flow ratio in FY2026"


@pytest.mark.parametrize(
    "definition",
    [
        "operating cash flow divided by total current liabilities",
        "cash from operations / total current liabilities",
        "net cash provided by operating activities over current liabilities",
    ],
)
def test_explicit_ratio_plan(definition, monkeypatch):
    question = f"{BASE}, defined as {definition}."
    parsed = RuleParser().parse(question, CATALOG)
    assert parsed.family == "operating_cash_flow_ratio"
    assert parsed.expression and parsed.operation == "multi_hop"
    assert [
        (leaf.metric, leaf.statement, leaf.period)
        for leaf in iter_leaves(parsed.expression)
    ] == [
        ("operating_cash_flow", "cash_flow", "FY2026"),
        ("current_liabilities", "balance", "FY2026"),
    ]
    assert not scope_problem(question, "Example Corp")
    assert scope_problem(question + " for Tesla", "Example Corp")
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("LLM_API_KEY", "unused-test-key")
    parser = LLMParser()
    monkeypatch.setattr(parser, "_request", lambda *_: pytest.fail("Provider invoked"))
    assert parser.parse(question, CATALOG) == parsed


@pytest.mark.parametrize(
    "suffix",
    [
        "",
        " defined as current liabilities / operating cash flow",
        " defined as operating cash flow current liabilities",
        " defined as operating cash flow divided by current liabilities and revenue",
        " defined as operating cash flow divided by average current liabilities",
        " defined as operating cash flow divided by current liabilities / 2",
        " defined as operating cash flow divided by current liabilities plus 10",
        " defined as operating cash flow divided by current liabilities as a percentage",
        " defined as operating cash flow divided by current liabilities in Q1",
        " defined as operating cash flow divided by current liabilities in FY2025",
        " defined as operating cash flow divided by current liabilities and current ratio",
    ],
)
def test_unsupported_variants(suffix):
    parsed = RuleParser().parse(BASE + suffix, CATALOG)
    assert parsed.needs_clarification and parsed.expression is None


def test_missing_catalog_evidence():
    parsed = RuleParser().parse(
        BASE + " defined as operating cash flow divided by current liabilities",
        Catalog(("operating_cash_flow",), CATALOG.periods),
    )
    assert parsed.needs_clarification and parsed.expression is None


def _facts():
    common = {
        "document_id": "doc",
        "company": "Example Corp",
        "scope": "consolidated",
        "period": "FY2026",
        "period_end_date": date(2026, 9, 26),
        "fact_type": "monetary",
        "currency": "USD",
        "scale": 1,
    }
    return {
        "F1": Fact(
            fact_id="F1",
            metric_normalized="operating_cash_flow",
            statement="cash_flow",
            period_type="duration",
            value=Decimal(-50),
            **common,
        ),
        "F2": Fact(
            fact_id="F2",
            metric_normalized="current_liabilities",
            statement="balance",
            period_type="instant",
            value=Decimal(100),
            **common,
        ),
    }


def test_fiscal_alignment_allows_negative_reported_cash_flow():
    facts = _facts()
    tree = parse("ratio(F1,F2)")
    assert annual_operating_cash_flow_ratio(tree, facts).anchor
    facts["F1"].period_start_date = date(2025, 9, 28)
    assert annual_operating_cash_flow_ratio(tree, facts).anchor


@pytest.mark.parametrize(
    "key,field,value",
    [
        ("F1", "period_start_date", date(2026, 7, 1)),
        ("F1", "period_end_date", None),
        ("F1", "period_end_date", date(2026, 9, 25)),
        ("F1", "period_type", "instant"),
        ("F1", "statement", "income"),
        ("F2", "period", "FY2025"),
        ("F2", "period_type", "duration"),
        ("F2", "period_end_date", None),
        ("F2", "document_id", "another-doc"),
        ("F2", "value", Decimal(-1)),
        ("F2", "value", Decimal(0)),
    ],
)
def test_fiscal_alignment_rejects_bad_evidence(key, field, value):
    facts = _facts()
    setattr(facts[key], field, value)
    result = annual_operating_cash_flow_ratio(parse("ratio(F1,F2)"), facts)
    assert result.applicable and result.anchor is None


@pytest.mark.parametrize(
    "statements",
    [
        "cash flow statement and balance sheet",
        "statement of cash flows and statement of financial position",
    ],
)
def test_bundled_pdf_ratio(client, monkeypatch, statements):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setenv("MAX_UPLOAD_BYTES", str(REPORT.stat().st_size))
    owner = {"X-Session-Id": "ocf-ratio-owner"}
    uploaded = client.post(
        "/documents",
        headers=owner,
        files={"file": ("apple.pdf", REPORT.read_bytes(), "application/pdf")},
        data={"company": "Apple Inc."},
    )
    assert uploaded.status_code == 202
    doc = uploaded.json()["document_id"]
    question = BASE + (
        " defined as operating cash flow divided by current liabilities "
        f"using information from the {statements}"
    )
    response = client.post(
        "/ask", headers=owner, json={"document_id": doc, "question": question}
    )
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "verified", result
    assert result["result"]["result_type"] == "ratio"
    assert len(result["operands"]) == len(result["citations"]) == 2
    assert [f["metric_normalized"] for f in result["operands"]] == [
        "operating_cash_flow",
        "current_liabilities",
    ]
    assert all(c["passed"] for c in result["checks"])
    assert result["python_replay_status"] == "matched"
    assert "at fiscal year end" in result["answer"]
    with localcontext() as ctx:
        ctx.prec = 34
        assert Decimal(result["result"]["value"]) == Decimal(145097) / Decimal(169915)
    # Compare with actual source cells independently read from the bundled PDF.
    import pymupdf

    with pymupdf.open(REPORT) as pdf:
        vals = []
        for citation in result["citations"]:
            page = pdf[citation["pdf_page_index"]]
            raw = page.get_textbox(pymupdf.Rect(citation["bbox"])).strip()
            vals.append(Decimal(raw.replace(",", "").replace("$", "").strip()))
        with localcontext() as ctx:
            ctx.prec = 34
            assert Decimal(result["result"]["value"]) == vals[0] / vals[1]


def test_question_verifies_operand_order_and_period():
    facts = _facts()
    rows = list(facts.values())
    q = BASE + " defined as cash from operations / current liabilities"
    assert question_check(q, "Example Corp", rows, ["F1", "F2"], "ratio(F1,F2)").passed
    assert not question_check(
        q, "Example Corp", rows, ["F2", "F1"], "ratio(F2,F1)"
    ).passed
    assert not question_check(
        q, "Example Corp", rows, ["F1", "F2"], "margin(F1,F2)"
    ).passed
    assert not question_check(
        BASE, "Example Corp", rows, ["F1", "F2"], "ratio(F1,F2)"
    ).passed


def test_statement_aliases_do_not_allow_unrequested_evidence():
    facts = _facts()
    rows = list(facts.values())
    q = BASE + " defined as operating cash flow divided by current liabilities"
    assert question_check(
        q + " using the statement of cash flows and statement of financial position",
        "Example Corp",
        rows,
        ["F1", "F2"],
        "ratio(F1,F2)",
    ).passed
    for source in (
        "statement of financial position",
        "statement of income and statement of cash flows",
    ):
        assert not question_check(
            q + " using only the " + source,
            "Example Corp",
            rows,
            ["F1", "F2"],
            "ratio(F1,F2)",
        ).passed
