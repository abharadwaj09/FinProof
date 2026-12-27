"""Regression tests for typed ConstNode and extended dimensional arithmetic."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pymupdf
import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.calculation_engine.evaluator import Result, evaluate, evaluate_steps
from app.calculation_engine.parser import Call, Const, ProgramError, parse
from app.models import Fact
from app.question_parser.expression import (
    MAX_EXPR_CONSTANTS,
    MAX_EXPR_DEPTH,
    MAX_EXPR_LEAVES,
    MAX_EXPR_OPERANDS,
    ConstNode,
    ExprNode,
    LeafRef,
    iter_leaves,
)
from app.seed import REPORT
from app.verification.checks import expected_units, status, verify
from app.verification.question import _match_ast
from app.verification.recompute import recompute_steps


@pytest.fixture
def evidence(tmp_path):
    path = tmp_path / "const_source.pdf"
    facts: dict[str, Fact] = {}
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        specs = [
            ("F1", "100", "revenue", "FY2026", date(2026, 9, 26), "monetary", "USD"),
            (
                "F2",
                "25",
                "operating_income",
                "FY2026",
                date(2026, 9, 26),
                "monetary",
                "USD",
            ),
            ("F3", "0", "payables", "FY2026", date(2026, 9, 26), "monetary", "USD"),
            ("F4", "10", "receivables", "FY2026", date(2026, 9, 26), "monetary", "USD"),
            ("F5", "200", "revenue", "FY2025", date(2025, 9, 27), "monetary", "USD"),
            (
                "F6",
                "40",
                "operating_income",
                "FY2025",
                date(2025, 9, 27),
                "monetary",
                "USD",
            ),
            ("F7", "50", "revenue", "FY2024", date(2024, 9, 28), "monetary", "USD"),
            (
                "F8",
                "5",
                "operating_income",
                "FY2024",
                date(2024, 9, 28),
                "monetary",
                "USD",
            ),
        ]
        for i, (key, raw, metric, period, end_date, ftype, curr) in enumerate(specs, 1):
            y = 40 * i
            page.insert_text((40, y), raw)
            facts[key] = Fact(
                fact_id=key,
                document_id="doc",
                company="Test Corp",
                scope="consolidated",
                reporting_basis="GAAP",
                statement="income",
                section="operations",
                metric_normalized=metric,
                period=period,
                period_end_date=end_date,
                period_type="duration",
                value=Decimal(raw),
                raw_text=raw,
                scale=1,
                currency=curr,
                fact_type=ftype,
                pdf_page_index=0,
                bbox=[30, y - 20, 120, y + 8],
            )
        pdf.save(path)
    return facts, path


# --- 1. Allowed constants & parser validation ---


@pytest.mark.parametrize(
    "program,expected_const",
    [
        ("subtract(const(1,scalar),ratio(F2,F1))", Const("1", "scalar")),
        ("subtract(const( 1 , scalar ),ratio(F2,F1))", Const("1", "scalar")),
        ("multiply(const(360,days),ratio(F2,F1))", Const("360", "days")),
        ("multiply(const(365,days),ratio(F2,F1))", Const("365", "days")),
        ("multiply(ratio(F2,F1),const(365,days))", Const("365", "days")),
    ],
)
def test_allowed_constants_parse_without_fact_references(program, expected_const):
    tree = parse(program)
    assert expected_const in tree.args
    refs = tree.references()
    assert refs == ("F2", "F1")
    assert all("const" not in r for r in refs)


@pytest.mark.parametrize(
    "bad_program",
    [
        # Arbitrary numeric literals remain rejected
        "add(1,F1)",
        "subtract(1,ratio(F2,F1))",
        "multiply(365,ratio(F2,F1))",
        "multiply(360,ratio(F2,F1))",
        "add(3.14,F1)",
        # Disallowed constant values
        "subtract(const(0,scalar),ratio(F2,F1))",
        "subtract(const(2,scalar),ratio(F2,F1))",
        "subtract(const(-1,scalar),ratio(F2,F1))",
        "multiply(const(100,percent),ratio(F2,F1))",
        "multiply(const(364,days),ratio(F2,F1))",
        "multiply(const(366,days),ratio(F2,F1))",
        # Invalid constant-unit combinations
        "multiply(const(1,days),ratio(F2,F1))",
        "subtract(const(365,scalar),ratio(F2,F1))",
        "subtract(const(360,scalar),ratio(F2,F1))",
        "multiply(const(360,ratio),ratio(F2,F1))",
        "subtract(const(1,percent),ratio(F2,F1))",
        # Malformed const syntax / nested / root-only
        "const(1,scalar)",
        "const(365,days)",
        "subtract(const(),ratio(F2,F1))",
        "subtract(const(1),ratio(F2,F1))",
        "subtract(const(1,),ratio(F2,F1))",
        "subtract(const(1,scalar,extra),ratio(F2,F1))",
        "subtract(const(add(F1,F2),days),ratio(F2,F1))",
        "const(",
        # Growth ops must take direct fact leaves, never constants
        "percent_change(const(1,scalar),F1)",
        "cagr(const(1,scalar),F1)",
    ],
)
def test_parser_rejects_disallowed_or_malformed_constants(bad_program):
    with pytest.raises(ProgramError):
        parse(bad_program)


def test_parser_preserves_depth_length_and_token_limits():
    with pytest.raises(ProgramError, match="nesting"):
        parse("multiply(const(365,days),ratio(F2,F1))", max_depth=1)
    with pytest.raises(ProgramError, match="4096"):
        parse("multiply(const(365,days)," + (" " * 4096) + "ratio(F2,F1))")
    # Exceed 512 tokens using repeated average args
    many = ",".join(["const(365,days)"] * 100)
    with pytest.raises(ProgramError, match="Too many tokens"):
        parse(f"average({many})")


# --- 2. Strict Pydantic ConstNode & ExprNode bounds ---


def test_const_node_strict_pydantic_validation():
    assert ConstNode(value="1", unit="scalar").kind == "const"
    assert ConstNode(value="360", unit="days").value == "360"
    assert ConstNode(value="365", unit="days").unit == "days"

    with pytest.raises(ValidationError):
        ConstNode(value=1, unit="scalar")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        ConstNode(value="2", unit="scalar")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        ConstNode(value="1", unit="days")
    with pytest.raises(ValidationError):
        ConstNode(value="365", unit="scalar")
    with pytest.raises(ValidationError):
        ConstNode(value="1", unit="scalar", extra_field="nope")  # type: ignore[call-arg]


def test_expr_node_bounds_and_iter_leaves_exclude_constants():
    leaf_a = LeafRef(metric="payables", period="FY2026", statement="balance")
    leaf_b = LeafRef(metric="cost_of_revenue", period="FY2026", statement="income")
    dpo = ExprNode(
        op="multiply",
        args=[
            ConstNode(value="365", unit="days"),
            ExprNode(op="ratio", args=[leaf_a, leaf_b]),
        ],
    )
    leaves = iter_leaves(dpo)
    assert leaves == [leaf_a, leaf_b]
    assert all(isinstance(leaf, LeafRef) for leaf in leaves)

    # Constant forbidden in percent_change / cagr
    with pytest.raises(ValidationError):
        ExprNode(
            op="percent_change", args=[ConstNode(value="1", unit="scalar"), leaf_a]
        )
    with pytest.raises(ValidationError):
        ExprNode(op="cagr", args=[leaf_a, ConstNode(value="365", unit="days")])

    # Constant count limit enforced
    too_many_consts: ExprNode = ExprNode(
        op="average",
        args=[ConstNode(value="365", unit="days")] * MAX_EXPR_CONSTANTS,
    )
    assert len(too_many_consts.args) == MAX_EXPR_CONSTANTS
    with pytest.raises(ValidationError, match="max constants"):
        ExprNode(
            op="average",
            args=[
                ExprNode(
                    op="average",
                    args=[ConstNode(value="365", unit="days")] * 5,
                ),
                ExprNode(
                    op="average",
                    args=[ConstNode(value="365", unit="days")] * 4,
                ),
            ],
        )

    # Depth limit still enforced strictly (leaf is at depth 1)
    deep: ExprNode | LeafRef = leaf_a
    for _ in range(MAX_EXPR_DEPTH - 1):
        deep = ExprNode(op="add", args=[deep, leaf_b])
    with pytest.raises(ValidationError, match="max depth"):
        ExprNode(op="add", args=[deep, leaf_b])

    # Distinct references count against the evidence budget.
    refs = [
        LeafRef(metric="inventory", period=f"FY{year}")
        for year in range(2010, 2010 + MAX_EXPR_OPERANDS + 1)
    ]
    with pytest.raises(ValidationError, match="max operands"):
        ExprNode(
            op="average",
            args=[
                ExprNode(op="average", args=refs[:5]),
                ExprNode(op="average", args=refs[5:]),
            ],
        )

    # Reusing a reference in multiple steps does not require another source cell.
    repeated = ExprNode(
        op="average",
        args=[
            ExprNode(op="average", args=[leaf_a] * MAX_EXPR_OPERANDS),
            ExprNode(op="average", args=[leaf_b] * MAX_EXPR_OPERANDS),
        ],
    )
    assert len(iter_leaves(repeated)) == MAX_EXPR_LEAVES
    # All occurrences still consume the structural budget, including constants.
    with pytest.raises(ValidationError, match="max leaves"):
        ExprNode(op="add", args=[repeated, leaf_a])
    with pytest.raises(ValidationError, match="max leaves"):
        ExprNode(op="add", args=[repeated, ConstNode(value="1", unit="scalar")])


def test_match_ast_verifies_const_node_strictly():
    expr = ExprNode(
        op="multiply",
        args=[
            ConstNode(value="365", unit="days"),
            LeafRef(metric="revenue", period="FY2026", statement="income"),
        ],
    )
    f = Fact(
        fact_id="F1", metric_normalized="revenue", period="FY2026", statement="income"
    )
    ok, err = _match_ast(
        Call("multiply", (Const("365", "days"), "F1")), expr, {"F1": f}, None
    )
    assert ok and err is None

    ok, err = _match_ast(
        Call("multiply", (Const("360", "days"), "F1")), expr, {"F1": f}, None
    )
    assert not ok and err is not None

    ok, err = _match_ast(
        Call("multiply", (Const("1", "scalar"), "F1")), expr, {"F1": f}, None
    )
    assert not ok and err is not None


# --- 3. Extended dimensions & evaluator/recompute parity ---


@pytest.mark.parametrize(
    "program,expected_val,expected_type,expected_unit,expected_dim",
    [
        # days * ratio = days (both directions, 365 and 360)
        (
            "multiply(const(365,days),ratio(F2,F1))",
            "91.25",
            "number",
            "days",
            ("days", None),
        ),
        (
            "multiply(ratio(F2,F1),const(365,days))",
            "91.25",
            "number",
            "days",
            ("days", None),
        ),
        (
            "multiply(const(360,days),ratio(F2,F1))",
            "90",
            "number",
            "days",
            ("days", None),
        ),
        # 1 - ratio = ratio
        (
            "subtract(const(1,scalar),ratio(F2,F1))",
            "0.75",
            "ratio",
            "ratio",
            ("ratio", None),
        ),
        # days + days = days and days - days = days
        (
            "add(multiply(const(365,days),ratio(F2,F1)),multiply(const(365,days),ratio(F4,F1)))",
            "127.75",
            "number",
            "days",
            ("days", None),
        ),
        (
            "subtract(add(multiply(const(365,days),ratio(F2,F1)),multiply(const(365,days),ratio(F4,F1))),multiply(const(365,days),ratio(F4,F1)))",
            "91.25",
            "number",
            "days",
            ("days", None),
        ),
        # average of compatible percentages = percentage
        (
            "average(margin(F2,F1),margin(F6,F5))",
            "22.5",
            "percent",
            "%",
            ("percent", None),
        ),
        # 3-year average margin
        (
            "average(margin(F2,F1),margin(F6,F5),margin(F8,F7))",
            "18.33333333333333333333333333333333",
            "percent",
            "%",
            ("percent", None),
        ),
        # percentage - percentage = percentage points
        (
            "subtract(margin(F2,F1),margin(F6,F5))",
            "5",
            "percent",
            "pp",
            ("percentage_points", None),
        ),
    ],
)
def test_extended_dimensions_evaluator_and_recompute_parity(
    evidence, program, expected_val, expected_type, expected_unit, expected_dim
):
    facts, path = evidence
    tree = parse(program)

    eval_res = evaluate(tree, facts)
    assert isinstance(eval_res, Result)
    assert eval_res.value == Decimal(expected_val)
    assert eval_res.result_type == expected_type
    assert eval_res.unit == expected_unit

    eval_steps = evaluate_steps(tree, facts)
    assert isinstance(eval_steps, list)
    for step in eval_steps:
        assert all("const(" not in fid for fid in step.fact_ids)
        assert all("const(" not in dep for dep in step.depends_on)

    rec_val, rec_steps, _ = recompute_steps(tree, facts)
    assert rec_val == eval_res.value
    assert len(rec_steps) == len(eval_steps)
    assert rec_steps[-1].dimension == expected_dim
    assert expected_units(rec_steps[-1].dimension) == (expected_type, expected_unit)
    for r_step in rec_steps:
        assert all("const(" not in fid for fid in r_step.fact_ids)
        assert all("const(" not in dep for dep in r_step.depends_on)

    checks = verify(
        tree,
        facts,
        path,
        eval_res.value,
        result_units=(eval_res.result_type, eval_res.unit),
        expected_steps=[
            {
                "step_id": s.step_id,
                "op": s.op,
                "inputs": list(s.inputs),
                "fact_ids": list(s.fact_ids),
                "depends_on": list(s.depends_on),
                "value": str(s.result.value),
                "unit": s.result.unit,
                "result_type": s.result.result_type,
            }
            for s in eval_steps
        ],
    )
    assert status(checks) == "verified", checks


@pytest.mark.parametrize(
    "bad_dim_program",
    [
        # Wrong subtraction direction: ratio - 1 rejected
        "subtract(ratio(F2,F1),const(1,scalar))",
        # Scalar cannot combine with currency or add to ratio
        "add(const(1,scalar),F1)",
        "add(const(1,scalar),ratio(F2,F1))",
        "multiply(const(1,scalar),F1)",
        "multiply(const(1,scalar),ratio(F2,F1))",
        "divide(const(1,scalar),const(1,scalar))",
        # Days cannot multiply currency or divide or enter percent ops
        "multiply(const(365,days),F1)",
        "multiply(const(365,days),const(360,days))",
        "divide(const(365,days),const(360,days))",
        "add(const(365,days),F1)",
        # Mixing % and pp in average is rejected
        "average(margin(F2,F1),subtract(margin(F2,F1),margin(F6,F5)))",
    ],
)
def test_incompatible_dimensions_rejected_by_both_evaluator_and_recompute(
    evidence, bad_dim_program
):
    facts, path = evidence
    tree = parse(bad_dim_program)

    eval_res = evaluate(tree, facts)
    assert eval_res.code == "unit_mismatch"

    rec_val, _, _ = recompute_steps(tree, facts)
    assert rec_val is None

    checks = verify(tree, facts, path, None)
    assert status(checks) == "insufficient_evidence"


def test_pure_constant_program_fails_closed(evidence):
    facts, path = evidence
    tree = parse("add(const(365,days),const(360,days))")
    assert tree.references() == ()
    checks = verify(tree, facts, path, Decimal(725))
    assert checks[0].name == "operand_exists" and not checks[0].passed
    assert status(checks) == "insufficient_evidence"


def test_division_by_zero_with_constants(evidence):
    facts, path = evidence
    for program in (
        "multiply(const(365,days),ratio(F2,F3))",
        "subtract(const(1,scalar),ratio(F2,F3))",
    ):
        tree = parse(program)
        assert evaluate(tree, facts).code == "division_by_zero"
        rec_val, _, _ = recompute_steps(tree, facts)
        assert rec_val is None
        assert status(verify(tree, facts, path, None)) == "insufficient_evidence"


def test_calculate_endpoint_constants_no_citations_or_operands(client, monkeypatch):
    headers = {"X-Session-Id": "const-api-test"}
    monkeypatch.setenv("MAX_UPLOAD_BYTES", str(REPORT.stat().st_size))
    upload = client.post(
        "/documents",
        headers=headers,
        files={"file": ("apple.pdf", REPORT.read_bytes(), "application/pdf")},
        data={"company": "Apple Inc."},
    )
    assert upload.status_code == 202
    doc = upload.json()["document_id"]
    with Session(client.app.state.engine) as db:
        keys = {
            (f.metric_normalized, f.period): f.fact_id
            for f in db.scalars(
                select(Fact).filter_by(document_id=doc, statement="income")
            )
        }
    rev_26 = keys["revenue", "FY2026"]
    op_26 = keys["operating_income", "FY2026"]
    rev_25 = keys["revenue", "FY2025"]
    op_25 = keys["operating_income", "FY2025"]

    # 1. days * ratio = days
    r_days = client.post(
        "/calculate",
        headers=headers,
        json={
            "document_id": doc,
            "program": f"multiply(const(365,days),ratio({op_26},{rev_26}))",
        },
    )
    assert r_days.status_code == 200, r_days.text
    d = r_days.json()
    assert d["status"] == "verified"
    assert d["result"]["result_type"] == "number"
    assert d["result"]["unit"] == "days"
    assert d["answer"].endswith(" days")
    assert len(d["operands"]) == 2
    assert len(d["citations"]) == 2
    assert {o["fact_id"] for o in d["operands"]} == {op_26, rev_26}
    assert {c["fact_id"] for c in d["citations"]} == {op_26, rev_26}
    assert all("const(" not in fid for s in d["steps"] for fid in s["fact_ids"])

    # 2. 1 - ratio = ratio
    r_ret = client.post(
        "/calculate",
        headers=headers,
        json={
            "document_id": doc,
            "program": f"subtract(const(1,scalar),ratio({op_26},{rev_26}))",
        },
    )
    assert r_ret.status_code == 200, r_ret.text
    ret = r_ret.json()
    assert ret["status"] == "verified"
    assert ret["result"]["result_type"] == "ratio"
    assert ret["result"]["unit"] == "ratio"
    assert len(ret["operands"]) == 2
    assert len(ret["citations"]) == 2

    # 3. average of compatible percentages = percent
    r_avg = client.post(
        "/calculate",
        headers=headers,
        json={
            "document_id": doc,
            "program": f"average(margin({op_26},{rev_26}),margin({op_25},{rev_25}))",
        },
    )
    assert r_avg.status_code == 200, r_avg.text
    avg = r_avg.json()
    assert avg["status"] == "verified"
    assert avg["result"]["result_type"] == "percent"
    assert avg["result"]["unit"] == "%"

    # 4. Disallowed constant rejected with HTTP 422
    r_bad = client.post(
        "/calculate",
        headers=headers,
        json={
            "document_id": doc,
            "program": f"multiply(const(364,days),ratio({op_26},{rev_26}))",
        },
    )
    assert r_bad.status_code == 422
    assert r_bad.json()["code"] == "invalid_constant"


def test_expression_budget_supports_reused_sources_in_nested_formulas():
    def stock(metric, year):
        return LeafRef(metric=metric, period=f"FY{year}", statement="balance")

    def flow(metric):
        return LeafRef(metric=metric, period="FY2026", statement="income")

    def avg(first, last):
        return ExprNode(op="average", args=[first, last])

    def days(numerator, denominator):
        return ExprNode(
            op="multiply",
            args=[
                ConstNode(value="365", unit="days"),
                ExprNode(op="ratio", args=[numerator, denominator]),
            ],
        )

    opening_inventory = stock("inventory", 2025)
    closing_inventory = stock("inventory", 2026)
    cost = flow("cost_of_revenue")
    purchases = ExprNode(
        op="add",
        args=[
            cost.model_copy(update={"role": "purchases_base"}),
            ExprNode(
                op="subtract",
                args=[closing_inventory, opening_inventory],
            ),
        ],
    )
    dio = days(avg(opening_inventory, closing_inventory), cost)
    dso = days(
        avg(stock("receivables", 2025), stock("receivables", 2026)), flow("revenue")
    )
    dpo = days(avg(stock("payables", 2025), stock("payables", 2026)), purchases)
    tree = ExprNode(
        op="subtract",
        args=[ExprNode(op="add", args=[dio, dso]), dpo],
    )
    refs = iter_leaves(tree)
    assert len(refs) == 11
    assert len({(ref.metric, ref.period, ref.statement) for ref in refs}) == 8
    # This tests planning capacity only, not temporal or arithmetic verification.
