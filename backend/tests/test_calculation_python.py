from datetime import date
from decimal import Decimal
from subprocess import TimeoutExpired

import pytest

from app import calculation_python
from app.calculation_engine.evaluator import Failure, evaluate, operand
from app.calculation_engine.parser import parse
from app.calculation_python import (
    execute_python,
    generate_calculation_python,
    generate_lookup_python,
)
from app.models import Fact


def _fact(
    fact_id: str,
    value: str,
    metric: str,
    period: str,
    end_date: date,
) -> Fact:
    return Fact(
        fact_id=fact_id,
        document_id="doc",
        company="Example Corp",
        statement="income",
        section="operations",
        metric_raw=metric.replace("_", " "),
        metric_normalized=metric,
        value=Decimal(value),
        raw_text=value,
        scale=1,
        currency="USD",
        fact_type="monetary",
        period=period,
        period_start_date=date(end_date.year - 1, 1, 1),
        period_end_date=end_date,
        period_type="duration",
        scope="consolidated",
        reporting_basis="GAAP",
        restated=False,
        pdf_page_index=0,
        printed_page_number=1,
        table_id="table-1",
        row=1,
        col=1,
        bbox=[10, 10, 50, 30],
        extraction_method="test",
        extraction_confidence=1.0,
    )


@pytest.fixture
def facts():
    return {
        "F1": _fact("F1", "100", "revenue", "FY2024", date(2024, 9, 28)),
        "F2": _fact("F2", "120", "revenue", "FY2026", date(2026, 9, 26)),
        "F3": _fact("F3", "30", "operating_income", "FY2026", date(2026, 9, 26)),
    }


@pytest.mark.parametrize(
    "program",
    [
        "percent_change(F2,F1)",
        "margin(F3,F2)",
        "average(F1,F2)",
        "subtract(margin(F3,F2),margin(F1,F2))",
        "multiply(const(365,days),ratio(F3,F2))",
        "cagr(F1,F2)",
    ],
)
def test_server_python_replay_exactly_matches_decimal_engine(facts, program):
    tree = parse(program)
    engine = evaluate(tree, facts)
    assert not isinstance(engine, Failure)
    code = generate_calculation_python(tree, facts)
    replay = execute_python(code)

    assert replay.error is None
    assert replay.output is not None
    assert replay.value == engine.value
    assert Decimal(replay.output.strip()) == engine.value
    assert code.startswith(
        "from decimal import Context, Decimal, ROUND_HALF_EVEN, localcontext"
    )
    assert "Example Corp" not in code
    assert "import os" not in code
    assert "open(" not in code


def test_replay_supports_more_than_eight_financial_inputs():
    facts = {
        f"F{index}": _fact(
            f"F{index}",
            str(index + 1),
            f"metric_{index}",
            "FY2026",
            date(2026, 9, 26),
        )
        for index in range(28)
    }
    tree = parse(f"average({','.join(facts)})")
    engine = evaluate(tree, facts)
    code = generate_calculation_python(tree, facts)
    replay = execute_python(code)

    assert not isinstance(engine, Failure)
    assert replay.error is None
    assert replay.value == engine.value
    assert "f_1 = Decimal" in code


def test_lookup_python_replays_scaled_source_value(facts):
    fact = facts["F1"]
    fact.scale = 1_000_000
    engine = operand(fact)
    assert not isinstance(engine, Failure)
    code = generate_lookup_python(fact)
    replay = execute_python(code)

    assert replay.error is None
    assert replay.value == engine.value
    assert "a = Decimal" in code
    assert "revenue FY2024 statement page_1" in code


@pytest.mark.parametrize(
    "malicious",
    [
        "import os",
        "from decimal import Decimal\nimport socket",
        "from decimal import Decimal\nx = open('/etc/passwd').read()",
        "from decimal import Decimal\nx = Decimal('1').__class__",
        "from decimal import Decimal\nx = __import__('os')",
        "from decimal import Decimal\nwhile True:\n    pass",
        (
            "from decimal import Context, Decimal, ROUND_HALF_EVEN, localcontext\n"
            "with localcontext(Context(prec=34, rounding=ROUND_HALF_EVEN)):\n"
            "    result = Decimal('2') ** 999999999\n"
            "    print(result)"
        ),
        (
            "from decimal import Context, Decimal, ROUND_HALF_EVEN, localcontext\n"
            "with localcontext(Context(prec=34, rounding=ROUND_HALF_EVEN)):\n"
            "    result = Decimal('1E+999999999')\n"
            "    print(result)"
        ),
    ],
)
def test_restricted_runner_rejects_non_template_python(malicious):
    result = execute_python(malicious)
    assert result.error is not None
    assert result.value is None
    assert result.output is None


def test_generated_template_ast_rejects_forbidden_operations(facts):
    valid = generate_lookup_python(facts["F1"])
    forbidden = (
        valid.replace("result = a", "result = a.__class__"),
        valid.replace("result = a", "result = open('/tmp/finproof', 'w')"),
        valid.replace("result = a", "result = __import__('os')"),
        valid.replace("result = a", "result = a ** 999999999"),
        valid.replace('Decimal("100")', 'Decimal("1E+999999999")'),
        valid.replace(
            "from decimal import ",
            "import socket\\nfrom decimal import ",
        ),
    )
    for code in forbidden:
        replay = execute_python(code)
        assert replay.error is not None
        assert replay.value is None


def test_python_timeout_fails_closed(facts, monkeypatch):
    code = generate_lookup_python(facts["F1"])

    def timeout(*args, **kwargs):
        raise TimeoutExpired(cmd="python", timeout=2)

    monkeypatch.setattr(calculation_python.subprocess, "run", timeout)
    replay = execute_python(code)
    assert replay.error is not None
    assert "2-second" in replay.error
    assert replay.value is None



def test_replay_preserves_safe_source_attribution(facts):
    first, second = facts["F1"], facts["F2"]
    first.source_kind = "footnote"
    first.note_number = "7"
    second.document_id = "other_document"
    tree = parse("subtract(F2,F1)")
    code = generate_calculation_python(tree, facts)
    assert "# doc_1 revenue FY2026 statement page_1" in code
    assert "# doc_2 footnote Note 7 revenue FY2024 page_1" in code
    assert "other_document" not in code
    replay = execute_python(code)
    assert replay.error is None
    assert replay.value == Decimal(20)

    first.note_number = "7\nimport os"
    first.metric_normalized = "revenue\nprint(999)"
    code = generate_calculation_python(tree, facts)
    assert "# doc_2 footnote financial_fact FY2024 page_1" in code
    assert "import os" not in code
    assert "print(999)" not in code
    assert execute_python(code).value == Decimal(20)
