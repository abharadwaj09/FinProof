"""Verify an /ask selection against the original text, including cache hits."""

import re

from app.calculation_engine.parser import Call, ProgramError, parse
from app.config import calculation_depth
from app.metrics import normalize, taxonomy
from app.question_parser.expression import ExprNode, LeafRef, has_double_counting
from app.question_parser.rules import (
    STATEMENT,
    STATEMENTS,
    Catalog,
    RuleParser,
    requested_periods,
)
from app.question_parser.scope import company_names, scope_problem

from .checks import Check


def _match_ast(
    tree: Call | str,
    expr: ExprNode | LeafRef,
    selected: dict[str, object],
    family: str | None,
) -> tuple[bool, str | None]:
    if isinstance(expr, LeafRef):
        if not isinstance(tree, str):
            return False, "The calculation structure does not match the question."
        fact = selected.get(tree)
        if fact is None:
            return False, "The requested evidence is missing."
        if fact.metric_normalized != expr.metric or fact.period != expr.period:
            return (
                False,
                "The selected metric or fiscal period does not match the question.",
            )
        if expr.statement and fact.statement != expr.statement:
            return False, "The selected statement does not match the question."
        return True, None

    if not isinstance(tree, Call) or len(tree.args) != len(expr.args):
        return False, "The calculation does not match the requested operands."

    # Verify Free Cash Flow CapEx sign handling independently of the planner.
    if (
        family
        in {
            "free_cash_flow",
            "free_cash_flow_change",
            "free_cash_flow_margin",
            "free_cash_flow_ratio",
        }
        and len(expr.args) == 2
        and isinstance(expr.args[0], LeafRef)
        and isinstance(expr.args[1], LeafRef)
        and expr.args[0].metric == "operating_cash_flow"
        and expr.args[1].metric == "capex"
    ):
        if not all(isinstance(c, str) for c in tree.args):
            return False, "Invalid free cash flow operand tree."
        capex_fact = selected.get(tree.args[1])
        if capex_fact is None:
            return False, "The requested evidence is missing."
        expected_op = "add" if capex_fact.value <= 0 else "subtract"
        if tree.op != expected_op:
            return (
                False,
                "Capital expenditure sign does not match the free cash flow operation.",
            )
    elif tree.op != expr.op:
        return False, "The calculation operation does not match the question."

    for child_call, child_expr in zip(tree.args, expr.args, strict=True):
        ok, detail = _match_ast(child_call, child_expr, selected, family)
        if not ok:
            return False, detail
    return True, None


def _verify_llm_multihop(
    question: str, text: str, tree: Call, facts: list, catalog: Catalog
) -> str | None:
    metrics = [f.metric_normalized or "" for f in facts]
    if not facts or any(not m for m in metrics) or has_double_counting(metrics):
        return "The expression contains invalid or double-counted metrics."
    asked_periods = set(requested_periods(text, catalog))
    used_periods = {f.period for f in facts}
    if asked_periods and not used_periods <= asked_periods:
        return "The selected fiscal periods do not match the question."
    if re.search(r"\b(?:quick ratio|acid[- ]test ratio)\b", text) and (
        tree.op != "ratio" or "current_assets" in metrics
    ):
        return "Quick ratio cannot substitute total current assets for liquid quick assets."
    if re.search(r"\b(?:net debt|debt[- ]to[- ]equity|total debt)\b", text) and (
        "total_liabilities" in metrics
    ):
        return "Total liabilities cannot be substituted for debt."
    if re.search(r"\b(?:free cash flow|fcf)\b", text) and not {
        "operating_cash_flow",
        "capex",
    } <= set(metrics):
        return "Free cash flow requires operating cash flow and capital expenditure."
    return None


def question_check(question, company, rows, ids, formula):
    def failed(detail):
        return Check("scope", False, detail)

    selected = {row.fact_id: row for row in rows}
    facts = [selected.get(i) for i in ids]
    if not facts or any(f is None for f in facts):
        return failed("The requested evidence is missing.")
    issuer = company or facts[0].company
    problem = scope_problem(question, issuer)
    if problem:
        return failed(problem)
    if any(
        not company_names(issuer).intersection(company_names(f.company)) for f in facts
    ):
        return failed("The selected facts belong to another company.")

    # Re-read the question without trusting the provider, resolved plan or cache.
    text = normalize(question)
    catalog = Catalog(
        tuple(sorted({r.metric_normalized for r in rows if r.metric_normalized})),
        tuple(sorted({r.period for r in rows if r.period}, reverse=True)),
    )
    request = RuleParser().parse(question, catalog)
    explicit = {STATEMENTS[m[0]] for m in STATEMENT.finditer(text)}

    if (
        request.operation == "multi_hop"
        and request.expression is not None
        and not request.reason
    ):
        if not formula:
            return failed("Missing formula for multi-hop question.")
        try:
            tree = parse(formula, calculation_depth())
        except ProgramError as exc:
            return failed(str(exc))
        ok, detail = _match_ast(tree, request.expression, selected, request.family)
        if not ok:
            return failed(detail)
        ordered_refs = list(dict.fromkeys(tree.references()))
        if list(ids) != ordered_refs:
            return failed("The calculation operands do not match the evidence list.")
        if any(
            f.metric_normalized not in taxonomy.get(f.statement, {})
            or (explicit and f.statement not in explicit)
            or ("consolidated" in text.split() and f.scope != "consolidated")
            for f in facts
        ):
            return failed(
                "The selected statement or scope does not match the question."
            )
        return Check(
            "scope",
            True,
            "Company, statement, metrics, periods and formula match the question.",
        )

    if request.reason and request.reason.startswith("No matching") and formula:
        try:
            tree = parse(formula, calculation_depth())
        except ProgramError as exc:
            return failed(str(exc))
        ordered_refs = list(dict.fromkeys(tree.references()))
        if list(ids) != ordered_refs:
            return failed("The calculation operands do not match the evidence list.")
        err = _verify_llm_multihop(question, text, tree, facts, catalog)
        if err:
            return failed(err)
        if any(
            f.metric_normalized not in taxonomy.get(f.statement, {})
            or (explicit and f.statement not in explicit)
            or ("consolidated" in text.split() and f.scope != "consolidated")
            for f in facts
        ):
            return failed(
                "The selected statement or scope does not match the question."
            )
        return Check(
            "scope", True, "Company, statement, metrics and periods match the question."
        )

    if request.reason:
        return failed(request.reason)
    periods = request.periods
    metrics = request.metrics
    if re.search(r"\bnet sales\b", text) and any(
        f.metric_normalized == "net_sales_excluding_other_income" for f in rows
    ):
        metrics = [
            "net_sales_excluding_other_income" if m == "revenue" else m for m in metrics
        ]
    operation = request.operation
    if len(periods) == 2 and len(metrics) == 1:
        wanted = [
            (metrics[0], year) for year in sorted(periods, reverse=operation != "cagr")
        ]
    elif len(periods) == 1:
        wanted = [(metric, periods[0]) for metric in metrics]
    else:
        return failed("The requested fiscal periods are unclear.")
    if [(f.metric_normalized, f.period) for f in facts] != wanted:
        return failed(
            "The selected metric or fiscal period does not match the question."
        )
    if any(
        f.metric_normalized not in taxonomy.get(f.statement, {})
        or (explicit and explicit != {f.statement})
        or ("consolidated" in text.split() and f.scope != "consolidated")
        for f in facts
    ):
        return failed("The selected statement or scope does not match the question.")
    op = "subtract" if operation == "difference" else operation
    expected = None if op == "lookup" else f"{op}({','.join(ids)})"
    if formula != expected:
        return failed("The calculation does not match the requested operands.")
    return Check(
        "scope", True, "Company, statement, metric and period match the question."
    )
