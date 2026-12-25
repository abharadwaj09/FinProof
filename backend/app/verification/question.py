"""Verify an /ask selection against the original text, including cache hits."""

import re

from app.calculation_engine.parser import Call, ProgramError, parse
from app.config import calculation_depth
from app.metrics import normalize, taxonomy
from app.question_parser.expression import (
    ExprNode,
    LeafRef,
    has_double_counting,
    iter_leaves,
    unsupported_exclusion_or_inclusion_error,
)
from app.question_parser.multihop import (
    BALANCE_STOCK_METRICS,
    CHANGE_WORDS,
    MARGIN_WORDS,
    RATIO_WORDS,
    _debt_expr,
    ordered_comparison_periods,
    plan_multihop,
)
from app.question_parser.rules import (
    NAMES,
    PHRASE,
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
    elif expr.op == "margin":
        if tree.op not in {"margin", "percent"}:
            return False, "The calculation operation does not match the question."
    elif tree.op != expr.op:
        return False, "The calculation operation does not match the question."

    for child_call, child_expr in zip(tree.args, expr.args, strict=True):
        ok, detail = _match_ast(child_call, child_expr, selected, family)
        if not ok:
            return False, detail
    return True, None


def _flatten_add(node: Call | str) -> list[str] | None:
    if isinstance(node, str):
        return [node]
    if node.op != "add":
        return None
    out: list[str] = []
    for child in node.args:
        flat = _flatten_add(child)
        if flat is None:
            return None
        out.extend(flat)
    return out


def _build_expected_multihop_for_fallback(
    question: str,
    text: str,
    catalog: Catalog,
) -> tuple[ExprNode | LeafRef | None, str | None, str | None]:
    """Independently map a fallback question into a closed supported formula family."""
    periods = requested_periods(text, catalog)
    if not periods:
        return None, None, "The requested fiscal periods are unclear."
    labels = STATEMENT.sub(" ", text)
    mentioned_metrics = list(
        dict.fromkeys(NAMES[m[0]] for m in PHRASE.finditer(labels))
    )
    intent_text = PHRASE.sub(" ", labels)

    # First reuse the deterministic planner in case an alternate trigger aligns cleanly.
    mh = plan_multihop(
        question,
        text,
        intent_text,
        mentioned_metrics,
        periods,
        catalog.metrics,
        catalog.periods,
    )
    if mh is not None:
        if mh.needs_clarification or mh.expression is None:
            return None, None, mh.reason or "The calculation cannot be verified."
        return mh.expression, mh.family, None

    # Paraphrase support for combined R&D and SG&A (optionally over revenue).
    has_rd = bool(re.search(r"\b(?:research(?: and development)?|r\s*&\s*d)\b", text))
    has_sga = bool(
        re.search(
            r"\b(?:selling(?:,? general(?: and administrative)?)?|sg\s*&\s*a)\b", text
        )
    )
    if (
        has_rd
        and has_sga
        and len(periods) == 1
        and {"research_and_development", "selling_general_administrative"}
        <= set(catalog.metrics)
    ):
        p = periods[0]
        add_expr = ExprNode(
            op="add",
            args=[
                LeafRef(metric="research_and_development", period=p),
                LeafRef(metric="selling_general_administrative", period=p),
            ],
        )
        if MARGIN_WORDS.search(text) or RATIO_WORDS.search(text):
            if "revenue" not in catalog.metrics or not re.search(
                r"\b(?:revenue|revenues|sales|net sales)\b", text
            ):
                return (
                    None,
                    None,
                    "The requested denominator cannot be independently verified.",
                )
            op = "margin" if MARGIN_WORDS.search(text) else "ratio"
            return (
                ExprNode(op=op, args=[add_expr, LeafRef(metric="revenue", period=p)]),
                "opex_share_of_revenue",
                None,
            )
        if not CHANGE_WORDS.search(text) and not has_double_counting(mentioned_metrics):
            return add_expr, "combined_opex", None

    # Closed fallback for total debt / net debt / debt-to-equity with synonyms like "total borrowings" or "net borrowings"
    if re.search(r"\b(?:total|gross)\s+borrowings?\b", text) and len(periods) == 1:
        debt_expr, _, debt_err = _debt_expr(text, periods[0], set(catalog.metrics))
        if debt_expr is None:
            return None, None, debt_err or "Debt definition cannot be verified."
        if isinstance(debt_expr, LeafRef):
            return (
                None,
                None,
                "Single-metric debt lookup cannot use multi-hop fallback.",
            )
        return debt_expr, "total_debt", None

    return (
        None,
        None,
        "The question is outside the verified multi-hop financial formula families.",
    )


def _verify_llm_multihop(
    question: str,
    text: str,
    tree: Call,
    facts: list,
    selected: dict[str, object],
    catalog: Catalog,
) -> str | None:
    metrics = [f.metric_normalized or "" for f in facts]
    if not facts or any(not m for m in metrics) or has_double_counting(metrics):
        return "The expression contains invalid or double-counted metrics."

    excl_err = unsupported_exclusion_or_inclusion_error(text, metrics)
    if excl_err:
        return excl_err

    asked_periods = requested_periods(text, catalog)
    used_periods = {f.period for f in facts}
    if (
        asked_periods
        and not used_periods <= set(asked_periods)
        and (
            len(asked_periods) != 1
            or not used_periods
            <= {asked_periods[0], f"FY{int(asked_periods[0][2:]) - 1}"}
        )
    ):
        return "The selected fiscal periods do not match the question."

    # Explicitly enforce percentage-point vs relative-percentage distinction.
    if (
        MARGIN_WORDS.search(text)
        and CHANGE_WORDS.search(text)
        and tree.op == "percent_change"
    ):
        return "Relative percentage change cannot replace a percentage-point margin change."
    if (
        re.search(
            r"\b(?:percentage[- ]points?|basis points?|pp)\b",
            text,
        )
        and tree.op == "percent_change"
    ):
        return "Percentage-point differences require subtracting percentages rather than relative percent_change."

    expected_expr, family, build_err = _build_expected_multihop_for_fallback(
        question, text, catalog
    )
    if build_err or expected_expr is None:
        return build_err or "The proposed calculation could not be verified."

    # Support commutative add-order for pure additive multi-year totals or combined sums.
    if family in {"combined_opex", "multi_year_total"}:
        flat_ids = _flatten_add(tree)
        if flat_ids is not None and len(flat_ids) == len(set(flat_ids)):
            actual_pairs = sorted(
                (selected[fid].metric_normalized, selected[fid].period)
                for fid in flat_ids
                if fid in selected
            )
            expected_leaves = iter_leaves(expected_expr)
            expected_pairs = sorted(
                (leaf.metric, leaf.period) for leaf in expected_leaves
            )
            if (
                len(actual_pairs) == len(flat_ids)
                and actual_pairs == expected_pairs
                and not (
                    family == "multi_year_total"
                    and any(
                        m in BALANCE_STOCK_METRICS or m.startswith(("eps_", "shares_"))
                        for m, _ in actual_pairs
                    )
                )
            ):
                return None

    # Allow operand ordering inside commutative add() of opex_share_of_revenue numerator only.
    if (
        family == "opex_share_of_revenue"
        and tree.op in {"margin", "percent", "ratio"}
        and len(tree.args) == 2
        and isinstance(expected_expr, ExprNode)
        and (
            (tree.op in {"margin", "percent"} and expected_expr.op == "margin")
            or tree.op == expected_expr.op
        )
    ):
        num_ids = _flatten_add(tree.args[0])
        denom_id = tree.args[1] if isinstance(tree.args[1], str) else None
        if (
            num_ids is not None
            and len(num_ids) == 2
            and len(set(num_ids)) == 2
            and denom_id
            and denom_id in selected
            and selected[denom_id].metric_normalized == "revenue"
        ):
            periods_used = {
                selected[i].period for i in [*num_ids, denom_id] if i in selected
            }
            num_metrics = {
                selected[i].metric_normalized for i in num_ids if i in selected
            }
            if periods_used == set(asked_periods) and num_metrics == {
                "research_and_development",
                "selling_general_administrative",
            }:
                return None

    ok, detail = _match_ast(tree, expected_expr, selected, family)
    if not ok:
        return detail or "The proposed expression does not match the question."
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
        excl_err = unsupported_exclusion_or_inclusion_error(
            text, [f.metric_normalized or "" for f in facts]
        )
        if excl_err:
            return failed(excl_err)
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
        err = _verify_llm_multihop(question, text, tree, facts, selected, catalog)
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
    excl_err = unsupported_exclusion_or_inclusion_error(
        text, [f.metric_normalized or "" for f in facts]
    )
    if excl_err:
        return failed(excl_err)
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
        ordered_p = (
            ordered_comparison_periods(text, list(periods))
            if operation == "difference"
            else sorted(periods, reverse=operation != "cagr")
        )
        wanted = [(metrics[0], year) for year in ordered_p]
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


def disclosure_question_check(
    question: str,
    company: str,
    rows: list,
    disclosure_items: list,
    ids: tuple[str, ...] | list[str],
    formula: str | None,
) -> Check:
    """Independently verify combined statement/footnote/reconciliation plans."""
    from app.disclosures import FootnoteFactProxy
    from app.question_parser.disclosure_plan import _requested_note, plan_disclosure

    def failed(detail: str) -> Check:
        return Check("scope", False, detail)

    if not ids:
        return failed("The requested disclosure evidence is missing.")
    facts_by_id: dict[str, object] = {row.fact_id: row for row in rows}
    for d in disclosure_items:
        facts_by_id[d.disclosure_id] = FootnoteFactProxy(d, company)

    facts = [facts_by_id.get(i) for i in ids]
    if any(f is None for f in facts):
        return failed(
            "One or more referenced footnote or statement operands are missing."
        )

    issuer = company or getattr(facts[0], "company", "")
    prob = scope_problem(question, issuer)
    if prob and "The requested company does not match" in prob:
        return failed(prob)
    if any(
        not company_names(issuer).intersection(company_names(getattr(f, "company", "")))
        for f in facts
    ):
        return failed("The selected facts belong to another company.")

    note_req = _requested_note(question)
    if note_req:
        fn_notes = {
            getattr(f, "note_number", None)
            for f in facts
            if getattr(f, "source_kind", "statement") == "footnote"
        }
        if not fn_notes or any(n != note_req for n in fn_notes):
            return failed(
                f"Selected evidence does not belong to requested Note {note_req}."
            )

    expected_plan = plan_disclosure(question, issuer, rows, disclosure_items)
    if expected_plan.mode != "numeric":
        return failed(
            expected_plan.clarification
            or "The disclosure question could not be independently verified."
        )
    if tuple(ids) != expected_plan.ids or formula != expected_plan.formula:
        return failed(
            "Selected disclosure operands or formula do not match the question."
        )

    text = normalize(question)
    if "consolidated" in text.split() and any(
        getattr(f, "scope", None) != "consolidated" for f in facts
    ):
        return failed("The selected reporting scope does not match the question.")

    if formula:
        try:
            tree = parse(formula, calculation_depth())
        except ProgramError as exc:
            return failed(str(exc))
        if list(ids) != list(dict.fromkeys(tree.references())):
            return failed(
                "The disclosure calculation operands do not match the evidence list."
            )

    return Check(
        "scope",
        True,
        "Company, note, metrics, periods and formula match the disclosure question.",
    )
