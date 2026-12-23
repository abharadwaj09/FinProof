"""Verify an /ask selection against the original text, including cache hits."""

import re

from app.metrics import normalize, taxonomy
from app.question_parser.rules import STATEMENT, STATEMENTS, Catalog, RuleParser
from app.question_parser.scope import company_names, scope_problem

from .checks import Check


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
    catalog = Catalog(
        (), tuple(sorted({r.period for r in rows if r.period}, reverse=True))
    )
    request = RuleParser().parse(question, catalog)
    if request.reason:
        return failed(request.reason)
    periods = request.periods
    metrics = request.metrics
    if re.search(r"\bnet sales\b", normalize(question)) and any(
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
    explicit = {STATEMENTS[m[0]] for m in STATEMENT.finditer(normalize(question))}
    if any(
        f.metric_normalized not in taxonomy.get(f.statement, {})
        or (explicit and explicit != {f.statement})
        or ("consolidated" in normalize(question).split() and f.scope != "consolidated")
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
