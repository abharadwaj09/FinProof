import ast
from datetime import date
from decimal import Decimal
from pathlib import Path

import pymupdf
import pytest

from app.calculation_engine.evaluator import Result, evaluate
from app.calculation_engine.parser import ProgramError, parse
from app.models import Fact
from app.verification.checks import status, verify


@pytest.fixture
def evidence(tmp_path):
    path = tmp_path / "source.pdf"
    facts = {}
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        for i, raw in enumerate(["100", "25", "0", "-5"], 1):
            key = f"F{i}"
            page.insert_text((40, 50 * i), raw)
            facts[key] = Fact(
                fact_id=key,
                document_id="doc",
                company="Test",
                scope="consolidated",
                reporting_basis="GAAP",
                statement="income",
                section="sales",
                metric_normalized="revenue",
                period="FY2026",
                period_end_date=date(2026, 9, 26),
                period_type="duration",
                value=Decimal(raw),
                raw_text=raw,
                scale=1,
                currency="USD",
                fact_type="monetary",
                pdf_page_index=0,
                bbox=[30, 50 * i - 25, 120, 50 * i + 10],
            )
        pdf.save(path)
    return facts, path


def earlier(fact):
    fact.period = "FY2024"
    fact.period_end_date = date(2024, 9, 28)


@pytest.mark.parametrize(
    "program,value,kind,unit",
    [
        ("add(F1,F2)", "125", "currency", "USD"),
        ("subtract(F1,F2)", "75", "currency", "USD"),
        ("divide(subtract(F1,F2), F2)", "3", "ratio", "ratio"),
        ("multiply(ratio(F2,F1),F1)", "25", "currency", "USD"),
        ("average(F1,F2,F4)", "40", "currency", "USD"),
        ("ratio(F2,F1)", "0.25", "ratio", "ratio"),
        ("margin(F2,F1)", "25", "percent", "%"),
        ("percent_change(F1,F2)", "300", "percent", "%"),
        ("cagr(F2,F1)", "100", "percent", "%"),
    ],
)
def test_operations(evidence, program, value, kind, unit):
    facts, path = evidence
    tree = parse(program)
    if tree.op in {"cagr", "percent_change"}:
        earlier(facts["F2"])
    result = evaluate(tree, facts)
    assert result == Result(Decimal(value), kind, unit)
    checks = verify(tree, facts, path, result.value)
    assert len(checks) == 7 and status(checks) == "verified"


@pytest.mark.parametrize(
    "text",
    [
        "__import__(os)",
        "__import__('os').system('id')",
        "add(F1,F2);exit()",
        "foo(F1,F2)",
        "add(F1)",
        "divide(F1,F2,F3)",
        "add(1,F1)",
        "average()",
        "F1",
        "add(F1,F2) F3",
        "cagr(add(F1,F2),F3)",
    ],
)
def test_reject_program(text):
    with pytest.raises(ProgramError):
        parse(text)


def test_depth():
    with pytest.raises(ProgramError, match="nesting"):
        parse("divide(subtract(F1,F2),F2)", 1)


@pytest.mark.parametrize(
    "program,code",
    [
        ("cagr(F1,F2)", "invalid_cagr"),
        ("cagr(F4,F1)", "invalid_cagr"),
        ("cagr(F3,F1)", "invalid_cagr"),
        ("divide(F2,F3)", "division_by_zero"),
        ("percent_change(F1,F3)", "division_by_zero"),
        ("ratio(F1,F3)", "division_by_zero"),
        ("add(F1,Unknown)", "unknown_fact"),
    ],
)
def test_structured_failure(evidence, program, code):
    facts, path = evidence
    for key in ("F2", "F3", "F4"):
        earlier(facts[key])
    tree = parse(program)
    assert evaluate(tree, facts).code == code
    assert status(verify(tree, facts, path, None)) == "insufficient_evidence"


def test_mixed_scales(evidence):
    facts, path = evidence
    facts["F1"].scale = 1000
    facts["F2"].scale = 1000000
    tree = parse("add(F1,F2)")
    result = evaluate(tree, facts)
    assert result == Result(Decimal(25100000), "currency", "USD")
    assert status(verify(tree, facts, path, result.value)) == "verified"


@pytest.mark.parametrize(
    "kind,currency", [("per_share", "USD"), ("count", None), ("monetary", "EUR")]
)
def test_units(evidence, kind, currency):
    facts, path = evidence
    facts["F2"].fact_type = kind
    facts["F2"].currency = currency
    for op in ("add", "margin", "ratio", "divide"):
        tree = parse(f"{op}(F1,F2)")
        assert evaluate(tree, facts).code == "unit_mismatch"
        assert not verify(tree, facts, path, None)[2].passed


@pytest.mark.parametrize("failure", ["missing", "page", "text", "box", "corrupt"])
def test_pdf_fails_closed(evidence, failure):
    facts, path = evidence
    f = facts["F1"]
    if failure == "missing":
        path.unlink()
    elif failure == "page":
        f.pdf_page_index = 1
    elif failure == "text":
        f.raw_text = "100.00"
    elif failure == "box":
        f.bbox = facts["F2"].bbox
    else:
        path.write_bytes(b"invalid")
    checks = verify(parse("add(F1,F2)"), facts, path, Decimal(125))
    assert checks[1].name == "source_text" and not checks[1].passed
    assert status(checks) == "insufficient_evidence"


def test_period_rules(evidence):
    facts, path = evidence

    def valid(program):
        return verify(parse(program), facts, path, None)[3].passed

    assert not valid("percent_change(F1,F2)")
    assert not valid("cagr(F1,F2)")
    earlier(facts["F2"])
    assert not valid("cagr(F1,F2)")
    assert not valid("margin(F1,F2)")
    facts["F2"].metric_normalized = "net_income"
    assert not valid("percent_change(F1,F2)")


def test_statement_exception(evidence):
    facts, path = evidence
    a, b = facts["F1"], facts["F2"]
    a.statement = "balance"
    b.statement = "cash_flow"
    b.section = "operating"
    b.metric_normalized = "change_in_receivables"

    def permitted(program):
        return verify(parse(program), facts, path, None)[4].passed

    assert not permitted("subtract(F1,F2)")
    assert not permitted("divide(F1,F2)")
    assert permitted("ratio(F1,F2)")
    assert permitted("margin(F1,F2)")
    a.statement = "cash_flow"
    a.section = "investing"
    assert not permitted("add(F1,F2)")
    earlier(b)
    assert not permitted("ratio(F1,F2)")


@pytest.mark.parametrize(
    "program,value",
    [("margin(F1,F2)", 400), ("margin(F4,F1)", -5), ("percent_change(F1,F2)", 399900)],
)
def test_warning_only(evidence, program, value):
    facts, path = evidence
    if program.startswith("percent"):
        earlier(facts["F2"])
        facts["F1"].scale = 1000
    checks = verify(parse(program), facts, path, Decimal(value))
    assert status(checks) == "verified_with_caveats"


def test_verification_import_boundary():
    for file in (Path(__file__).parents[1] / "app/verification").rglob("*.py"):
        for node in ast.walk(ast.parse(file.read_text())):
            if isinstance(node, ast.ImportFrom):
                names = [f"{node.module or ''}.{x.name}" for x in node.names]
            elif isinstance(node, ast.Import):
                names = [x.name for x in node.names]
            else:
                continue
            for name in names:
                assert "evaluator" not in name.split(".")
                if "calculation_engine" in name.split("."):
                    assert name.startswith("app.calculation_engine.parser.")


def test_annual_endpoints_only(evidence):
    facts, path = evidence
    earlier(facts["F2"])
    facts["F2"].period = "Q3 FY2024"
    tree = parse("cagr(F2,F1)")
    assert evaluate(tree, facts).code == "invalid_cagr"
    assert not verify(tree, facts, path, Decimal(100))[3].passed


def test_wrong_result_unit(evidence):
    facts, path = evidence
    checks = verify(
        parse("margin(F2,F1)"),
        facts,
        path,
        Decimal(25),
        result_units=("ratio", "ratio"),
    )
    assert not checks[2].passed and status(checks) == "insufficient_evidence"
