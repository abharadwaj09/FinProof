"""Verify an /ask selection against the original text, including cache hits."""

import re

from app.calculation_engine.parser import Call, Const, ProgramError, parse
from app.config import calculation_depth
from app.metrics import normalize, taxonomy
from app.question_parser.expression import (
    ConstNode,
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
    tree: Call | Const | str,
    expr: ExprNode | LeafRef | ConstNode,
    selected: dict[str, object],
    family: str | None,
) -> tuple[bool, str | None]:
    if isinstance(expr, ConstNode):
        if (
            not isinstance(tree, Const)
            or tree.value != expr.value
            or tree.unit != expr.unit
        ):
            return False, "The calculation constant does not match the question."
        return True, None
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


_ROA_PARENT_NUMERATOR = re.compile(
    r"\b(?:attributable to|excluding noncontrolling|after noncontrolling|"
    r"parent(?:-attributable)? net income|common (?:shareholders|stockholders))\b"
)
_ROA_CONSOLIDATED_NCI_NUMERATOR = re.compile(
    r"\b(?:including noncontrolling|before noncontrolling|"
    r"total consolidated net income|net income before noncontrolling)\b"
)


def _roa_numerator_ambiguity_error(
    text: str,
    tree,
    selected,
    rows,
    family: str | None = None,
) -> str | None:
    """Independently refuse ambiguous or mismatched ROA numerators."""
    if not isinstance(tree, Call) or tree.op != "margin" or len(tree.args) != 2:
        return None
    left_arg, right_arg = tree.args
    if not (
        isinstance(left_arg, str)
        and isinstance(right_arg, Call)
        and right_arg.op == "average"
        and len(right_arg.args) == 2
        and all(isinstance(a, str) for a in right_arg.args)
    ):
        return None
    if left_arg not in selected or any(a not in selected for a in right_arg.args):
        return None
    flow = selected[left_arg]
    stocks = [selected[a] for a in right_arg.args]
    is_roa_shape = (
        flow.statement == "income"
        and flow.metric_normalized
        in {"net_income", "income_including_noncontrolling_interests"}
        and all(
            s.statement == "balance" and s.metric_normalized == "total_assets"
            for s in stocks
        )
    )
    if family != "return_on_assets" and not is_roa_shape:
        return None
    flow_metric = getattr(flow, "metric_normalized", None)
    wants_parent = bool(_ROA_PARENT_NUMERATOR.search(text))
    wants_total_consol = bool(_ROA_CONSOLIDATED_NCI_NUMERATOR.search(text))
    if wants_parent and wants_total_consol:
        return "Conflicting ROA numerator wording specifies both parent-attributable and consolidated net income including noncontrolling interests."
    if (
        wants_total_consol
        and flow_metric != "income_including_noncontrolling_interests"
    ):
        return "Requested ROA numerator including noncontrolling interests is not supported by the selected parent-attributable net income fact."
    if wants_parent and flow_metric != "net_income":
        return "Requested parent-attributable ROA numerator does not match the selected consolidated net income fact."
    if wants_parent or wants_total_consol:
        return None
    flow_scaled = flow.value * flow.scale
    competing = [
        r
        for r in rows
        if r.document_id == flow.document_id
        and r.company == flow.company
        and r.period == flow.period
        and r.statement == "income"
        and r.currency == flow.currency
        and getattr(r, "scope", None) == getattr(flow, "scope", None)
        and getattr(r, "reporting_basis", None)
        == getattr(flow, "reporting_basis", None)
        and getattr(r, "restated", None) == getattr(flow, "restated", None)
        and r.metric_normalized
        in {"net_income", "income_including_noncontrolling_interests"}
        and r.metric_normalized != flow_metric
        and r.value.is_finite()
        and r.scale > 0
        and (r.value * r.scale) != flow_scaled
    ]
    if competing:
        return (
            "Ambiguous return on assets numerator: this filing reports both consolidated "
            "net income (including noncontrolling interests) and net income attributable "
            "to the parent for this period. Specify which numerator convention to use."
        )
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
    # Independently enforce an explicit requested percentage output, even if
    # the planner and resolver both misinterpret the requested calculation.
    if re.search(r"\bin (?:units of )?percent(?:s|age)?\b", text):
        if formula:
            try:
                unit_tree = parse(formula, calculation_depth())
            except ProgramError as exc:
                return failed(str(exc))
            if not isinstance(unit_tree, Call) or unit_tree.op not in {
                "percent_change",
                "margin",
                "cagr",
            }:
                return failed(
                    "The requested output is a percentage, not a monetary amount or ratio."
                )
        elif len(facts) != 1 or facts[0].fact_type != "percent":
            return failed(
                "The requested output is a percentage, not a monetary amount or ratio."
            )
    explicit = {STATEMENTS[m[0]] for m in STATEMENT.finditer(text)}
    if (
        request.family == "operating_cash_flow_ratio"
        and explicit
        and explicit != {"cash_flow", "balance"}
    ):
        return failed(
            "The operating cash flow ratio requires both the cash flow statement and balance sheet."
        )
    if (
        request.family in {"inventory_turnover", "return_on_assets"}
        and explicit
        and explicit != {"income", "balance"}
    ):
        label = (
            "Inventory turnover"
            if request.family == "inventory_turnover"
            else "Return on assets"
        )
        return failed(f"{label} requires both the income statement and balance sheet.")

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
        roa_err = _roa_numerator_ambiguity_error(
            text, tree, selected, rows, request.family
        )
        if roa_err:
            return failed(roa_err)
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
        roa_err = _roa_numerator_ambiguity_error(
            text, tree, selected, rows, request.family
        )
        if roa_err:
            return failed(roa_err)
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


def _flatten_disclosure_add(node: Call | str) -> list[str] | None:
    if isinstance(node, str):
        return [node]
    if node.op != "add" or len(node.args) != 2:
        return None
    left = _flatten_disclosure_add(node.args[0])
    right = _flatten_disclosure_add(node.args[1])
    if left is None or right is None:
        return None
    return [*left, *right]


def disclosure_question_check(
    question: str,
    company: str,
    rows: list,
    disclosure_items: list,
    ids: tuple[str, ...] | list[str],
    formula: str | None,
) -> Check:
    """Independently verify combined statement/footnote/reconciliation plans without calling the planner."""
    from app.disclosures import FootnoteFactProxy
    from app.question_parser.disclosure_plan import (
        _FOOTNOTE_METRICS,
        _extract_periods,
        _requested_note,
    )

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
    if prob and any(
        marker in prob
        for marker in (
            "The requested company does not match",
            "historical issuer name is not verified",
            "cannot establish the requested company",
            "is ambiguous across selected filings",
        )
    ):
        return failed(prob)
    if any(
        not company_names(issuer).intersection(company_names(getattr(f, "company", "")))
        for f in facts
    ):
        return failed("The selected facts belong to another company.")

    # Reject explicit standalone/unconsolidated scope when evidence is consolidated,
    # and reject named segment/division/region qualifiers absent from selected evidence.
    text = normalize(question)
    fact_ctx = " ".join(
        normalize(
            " ".join(
                str(getattr(f, attr, "") or "")
                for attr in (
                    "row_label",
                    "subsection_title",
                    "note_title",
                    "section",
                    "metric_raw",
                )
            )
        )
        for f in facts
    )
    fact_ctx_toks = set(fact_ctx.split())
    if re.search(r"\b(?:standalone|unconsolidated|parent[- ]only)\b", text) and any(
        getattr(f, "scope", None) == "consolidated" for f in facts
    ):
        return failed("The selected reporting scope does not match the question.")
    for seg_m in re.finditer(
        r"\b([a-z][a-z0-9]*(?:\s+[a-z][a-z0-9]*)?)\s+(?:segment|division|region|subsidiary|geography|geographic)\b",
        text,
    ):
        qual_toks = {
            t
            for t in seg_m.group(1).split()
            if len(t) >= 2
            and t
            not in {
                "the",
                "for",
                "of",
                "in",
                "by",
                "and",
                "from",
                "its",
                "this",
                "each",
            }
        }
        if qual_toks and not (qual_toks <= fact_ctx_toks):
            return failed(
                "The requested segment or reporting scope does not match the disclosure evidence."
            )

    # Reject explicit foreign issuer references in the question without rejecting
    # legitimate disclosure note/metric vocabulary that appears in the selected facts.
    from app.question_parser.scope import _LANGUAGE, leading_brand_alias

    allowed_issuer_toks: set[str] = set()
    for nm in company_names(issuer):
        allowed_issuer_toks.update(nm.split())
    lead = leading_brand_alias(issuer)
    if lead:
        allowed_issuer_toks.add(lead)
    _disc_stop = {
        "what",
        "which",
        "when",
        "where",
        "how",
        "why",
        "who",
        "was",
        "were",
        "is",
        "are",
        "did",
        "does",
        "do",
        "in",
        "on",
        "at",
        "of",
        "to",
        "for",
        "from",
        "by",
        "with",
        "and",
        "or",
        "the",
        "a",
        "an",
        "as",
        "vs",
        "versus",
        "between",
        "through",
        "during",
        "note",
        "notes",
        "item",
        "part",
        "table",
        "schedule",
        "form",
        "reconcile",
        "reconciliation",
        "compare",
        "compared",
        "difference",
        "change",
        "total",
        "combined",
        "sum",
        "plus",
        "minus",
        "calculate",
        "compute",
        "find",
        "give",
        "show",
        "report",
        "reported",
        "restated",
        "original",
        "originally",
        "consolidated",
        "usd",
        "eur",
        "gbp",
        "inr",
        "gaap",
        "ifrs",
        "sec",
        "fy",
        "q",
        "january",
        "february",
        "march",
        "april",
        "may",
        "june",
        "july",
        "august",
        "september",
        "october",
        "november",
        "december",
        "north",
        "south",
        "east",
        "west",
        "united",
        "states",
        "percent",
        "percentage",
        "ratio",
        "margin",
        "revenue",
        "revenues",
        "sales",
        "net",
        "gross",
        "income",
        "operating",
        "cash",
        "debt",
        "term",
        "maturity",
        "maturities",
        "inventory",
        "inventories",
        "raw",
        "materials",
        "finished",
        "goods",
        "work",
        "process",
        "services",
        "products",
        "deferred",
        "tax",
        "taxes",
        "payable",
        "foreign",
        "domestic",
        "bank",
        "banks",
        "balances",
        "balance",
        "sheet",
        "statement",
        "statements",
        "principal",
        "current",
        "liabilities",
        "assets",
        "equity",
        "expense",
        "expenses",
        "research",
        "development",
        "selling",
        "general",
        "administrative",
        "share",
        "points",
        "basis",
    }
    fn_metric_toks: set[str] = set()
    for pat, _key, lbl in _FOOTNOTE_METRICS:
        if pat.search(question):
            fn_metric_toks.update(normalize(lbl).split())
    allowed_prop_toks = (
        allowed_issuer_toks | _LANGUAGE | _disc_stop | fact_ctx_toks | fn_metric_toks
    )
    for m_prop in re.finditer(r"\b([A-Z][A-Za-z0-9&]{2,})(?:['’]s)?\b", question):
        raw_tok = m_prop.group(1)
        if re.fullmatch(r"FY\d{4}", raw_tok, re.IGNORECASE):
            continue
        low_tok = raw_tok.lower()
        if low_tok in allowed_prop_toks:
            continue
        # Only treat as a foreign entity if possessive (e.g. "IBM's"), or Title/mixed-case
        # proper name (never bare ALL-CAPS financial acronyms like CET1, EBITDA, EPS).
        is_possessive = m_prop.group(0).endswith(("'s", "’s"))
        has_lower = any(c.islower() for c in raw_tok)
        prefix = question[: m_prop.start()]
        after_entity_ctx = bool(
            re.search(
                r"\b(?:was|were|is|are|for|of|by|from|between|in|about|does|did)\s+$",
                prefix,
                re.IGNORECASE,
            )
        )
        if is_possessive or (has_lower and (after_entity_ctx or m_prop.start() > 0)):
            return failed(
                f"The requested company reference '{raw_tok}' does not match this filing."
            )

    # Reject company-level disclosures mislabeled as consolidated on a company-only filing
    stmt_scopes = {getattr(r, "scope", None) for r in rows if getattr(r, "scope", None)}
    if (
        stmt_scopes
        and "consolidated" not in stmt_scopes
        and any(getattr(f, "scope", None) == "consolidated" for f in facts)
    ):
        return failed(
            "Footnote operand claims consolidated scope on a company-only filing."
        )

    text = normalize(question)
    if "consolidated" in text.split() and any(
        getattr(f, "scope", None) != "consolidated" for f in facts
    ):
        return failed("The selected reporting scope does not match the question.")

    excl_err = unsupported_exclusion_or_inclusion_error(
        text, [getattr(f, "metric_normalized", None) or "" for f in facts]
    )
    if excl_err:
        return failed(excl_err)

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

    tree: Call | None = None
    if formula is not None:
        try:
            tree = parse(formula, calculation_depth())
        except ProgramError as exc:
            return failed(str(exc))
        raw_refs = tree.references()
        if len(raw_refs) != len(set(raw_refs)):
            return failed(
                "The calculation contains unintended duplicate operand references."
            )
        if list(ids) != list(dict.fromkeys(raw_refs)):
            return failed(
                "The disclosure calculation operands do not match the evidence list."
            )

    # Disambiguation check across distinct footnote cells (even when numeric values are identical)
    q_toks = set(text.split())
    for f in facts:
        if getattr(f, "source_kind", "statement") != "footnote":
            continue
        f_metric = getattr(f, "metric_normalized", None)
        f_period = getattr(f, "period", None)
        f_note = getattr(f, "note_number", None)
        raw_peers = [
            d
            for d in disclosure_items
            if d.evidence_type == "footnote_table_cell"
            and d.numeric_value is not None
            and d.metric_key == f_metric
            and d.period == f_period
            and (note_req is None or d.note_number == note_req)
            and (note_req is not None or d.note_number == f_note)
        ]
        # Collapse only genuine duplicate extractions of the exact same PDF cell
        seen_cells: set[tuple] = set()
        peers = []
        for d in raw_peers:
            cell_sig = (
                d.document_id,
                d.pdf_page_index,
                tuple(round(float(c), 1) for c in (d.bbox or [])),
                d.period,
                d.numeric_value,
            )
            if cell_sig not in seen_cells:
                seen_cells.add(cell_sig)
                peers.append(d)
        distinct_contexts = {
            (
                p.note_number,
                p.table_id or "",
                (p.row_label or "").strip().lower(),
                (p.subsection_title or "").strip().lower(),
            )
            for p in peers
        }
        if len(distinct_contexts) > 1:

            def _tok_score(
                row_lbl: str | None,
                sub_lbl: str | None,
                note_num: str | None,
                note_t: str | None,
            ) -> int:
                return len(
                    q_toks
                    & set(
                        normalize(
                            f"{row_lbl or ''} {sub_lbl or ''} note {note_num or ''} {note_t or ''}"
                        ).split()
                    )
                )

            f_score = _tok_score(
                getattr(f, "row_label", None),
                getattr(f, "subsection_title", None),
                getattr(f, "note_number", None),
                getattr(f, "note_title", None),
            )
            max_peer = max(
                _tok_score(p.row_label, p.subsection_title, p.note_number, p.note_title)
                for p in peers
                if p.disclosure_id != f.fact_id
            )
            if f_score <= max_peer:
                return failed(
                    "Ambiguous multiple footnote cells require exact line or note disambiguation."
                )

    # Guard against double-counting a total row alongside component rows
    row_labels_low = [
        (getattr(f, "row_label", None) or getattr(f, "metric_raw", "")).strip().lower()
        for f in facts
    ]
    if (
        any(re.match(r"^total\b", lbl) for lbl in row_labels_low)
        and len(facts) > 1
        and not re.search(r"\breconcil", text)
        and len({getattr(f, "period", None) for f in facts}) == 1
        and tree
        and tree.op == "add"
    ):
        return failed(
            "Cannot combine a total row with component rows in an additive calculation."
        )

    periods = _extract_periods(question)
    matched_metrics = [key for pat, key, _lbl in _FOOTNOTE_METRICS if pat.search(text)]

    # 0. Restatement comparison (restated minus originally reported)
    from app.restatement import (
        extract_metric_and_period,
        is_restatement_question,
        restatement_status_of,
    )

    if is_restatement_question(question):
        rmetric, rperiod = extract_metric_and_period(question)
        if (
            rmetric
            and rperiod
            and tree
            and tree.op == "subtract"
            and len(tree.args) == 2
        ):
            left = (
                facts_by_id.get(tree.args[0]) if isinstance(tree.args[0], str) else None
            )
            right = (
                facts_by_id.get(tree.args[1]) if isinstance(tree.args[1], str) else None
            )
            if (
                left is not None
                and right is not None
                and getattr(left, "period", None) == rperiod
                and getattr(right, "period", None) == rperiod
                and restatement_status_of(left) == "restated"
                and restatement_status_of(right) != "restated"
            ):
                return Check(
                    "scope",
                    True,
                    "Restated and originally reported operands match requested metric and period.",
                )
            return failed(
                "Restatement operands do not validly pair restated vs originally reported figures."
            )

    # 1. Maturity schedule range sum
    if re.search(r"\bmaturit(?:y|ies)\b", text) and re.search(
        r"\b(?:sum|total|combined)\b", text
    ):
        span = re.search(
            r"\b(?:from|between)\s+(20\d\d)\s+(?:to|and|through)\s+(20\d\d)\b", text
        )
        if not span or tree is None:
            return failed(
                "Maturity range calculation does not match a supported ascending range."
            )
        y0, y1 = int(span.group(1)), int(span.group(2))
        if y1 < y0 or (y1 - y0) > 6:
            return failed("Maturity range is invalid or exceeds 6 years.")
        expected_yrs = [str(y) for y in range(y0, y1 + 1)]
        flat = _flatten_disclosure_add(tree)
        if (
            flat is None
            or len(flat) != len(expected_yrs)
            or len(facts) != len(expected_yrs)
        ):
            return failed(
                "Maturity schedule calculation is missing intermediate buckets or contains extra operands."
            )
        if {getattr(f, "metric_normalized", None) for f in facts} != {
            f"debt_maturity_{y}" for y in expected_yrs
        }:
            return failed(
                "Maturity bucket metrics do not match the requested year range."
            )
        if len({getattr(f, "note_number", None) for f in facts}) != 1:
            return failed(
                "Maturity buckets must come from a single debt note schedule."
            )
        return Check(
            "scope",
            True,
            "Company, note, maturity buckets, and additive formula match the question.",
        )

    # 2. Disclosed component reconciliation vs primary statement total
    if re.search(r"\breconcil(?:e|ing|iation)\b", text):
        if len(periods) != 1 or tree is None or tree.op != "subtract":
            return failed(
                "Reconciliation requires a single period and primary minus component subtraction."
            )
        p = periods[0]
        primary_arg, comp_arg = tree.args
        if not isinstance(primary_arg, str):
            return failed(
                "Reconciliation left operand must be the primary statement total."
            )
        primary = facts_by_id.get(primary_arg)
        comp_ids = _flatten_disclosure_add(comp_arg)
        if primary is None or comp_ids is None or len(comp_ids) < 2:
            return failed(
                "Reconciliation requires summing at least two disclosed components."
            )
        if (
            getattr(primary, "source_kind", "statement") != "statement"
            or getattr(primary, "period", None) != p
        ):
            return failed(
                "Reconciliation primary total does not match the statement period."
            )
        comps = [facts_by_id.get(cid) for cid in comp_ids]
        if any(
            c is None
            or getattr(c, "source_kind", "statement") != "footnote"
            or getattr(c, "period", None) != p
            for c in comps
        ):
            return failed(
                "Reconciliation components must come from footnote disclosures for the requested period."
            )
        if re.search(r"\b(?:net sales|revenue)\b", text):
            if getattr(primary, "metric_normalized", None) not in {
                "revenue",
                "net_sales_excluding_other_income",
            }:
                return failed(
                    "Reconciliation primary operand must be revenue/net sales."
                )
            allowed_rev = {
                "iphone_revenue",
                "mac_revenue",
                "ipad_revenue",
                "wearables_revenue",
                "services_revenue",
            }
            if not all(
                getattr(c, "metric_normalized", None) in allowed_rev for c in comps
            ):
                return failed(
                    "Revenue reconciliation includes invalid component metrics."
                )
        elif re.search(r"\binventor", text):
            if getattr(primary, "metric_normalized", None) != "inventory":
                return failed("Reconciliation primary operand must be inventories.")
            if any(
                re.match(
                    r"^total\b",
                    (getattr(c, "row_label", None) or "").strip().lower(),
                )
                for c in comps
            ):
                return failed("Reconciliation components must not include total rows.")
        else:
            return failed("Unsupported reconciliation target.")
        return Check(
            "scope",
            True,
            "Reconciliation primary total, footnote components, and period match the question.",
        )

    # 3. Statement + Footnote Percentage Share
    if (
        len(periods) == 1
        and matched_metrics
        and re.search(r"\b(?:percent(?:age)?|share)\b", text)
    ):
        p = periods[0]
        if (
            tree is None
            or tree.op != "margin"
            or not isinstance(tree.args[0], str)
            or not isinstance(tree.args[1], str)
        ):
            return failed(
                "Component share must divide the footnote component by the requested total."
            )
        num = facts_by_id.get(tree.args[0])
        den = facts_by_id.get(tree.args[1])
        if (
            num is None
            or den is None
            or getattr(num, "source_kind", "statement") != "footnote"
            or getattr(num, "metric_normalized", None) != matched_metrics[0]
            or getattr(num, "period", None) != p
            or getattr(den, "period", None) != p
        ):
            return failed(
                "Component share numerator/denominator or period does not match the question."
            )
        fn_key = matched_metrics[0]
        den_m = getattr(den, "metric_normalized", None)
        if fn_key.endswith("_revenue") and den_m not in {
            "revenue",
            "net_sales_excluding_other_income",
        }:
            return failed("Revenue share denominator must be total revenue/net sales.")
        if fn_key.endswith("_inventory") and den_m != "inventory":
            return failed("Inventory share denominator must be total inventories.")
        if fn_key == "pretax_income_foreign" and den_m not in {
            "pretax_income",
            "income_before_income_taxes",
        }:
            return failed(
                "Foreign pretax share denominator must be total income before income taxes."
            )
        return Check(
            "scope",
            True,
            "Component share numerator, denominator, note, and period match the question.",
        )

    # 3b. General statement + footnote component share
    if (
        not matched_metrics
        and note_req
        and len(periods) == 1
        and re.search(r"\bwhat\s+percent(?:age)?\s+of\b", text)
        and tree is not None
        and tree.op in {"margin", "percent"}
        and len(tree.args) == 2
        and isinstance(tree.args[0], str)
        and isinstance(tree.args[1], str)
    ):
        p = periods[0]
        num = facts_by_id.get(tree.args[0])
        den = facts_by_id.get(tree.args[1])
        if (
            num is not None
            and den is not None
            and getattr(num, "source_kind", "statement") == "footnote"
            and getattr(num, "note_number", None) == note_req
            and getattr(num, "period", None) == p
            and getattr(den, "source_kind", "statement") == "statement"
            and getattr(den, "period", None) == p
        ):
            return Check(
                "scope",
                True,
                "Footnote numerator, statement denominator, note, and period match the question.",
            )

    # 4. Two-period comparison / difference
    if (
        len(matched_metrics) == 1
        and len(periods) == 2
        and re.search(
            r"\b(?:change|difference|minus|increase|decrease|vs|compared|between|from)\b",
            text,
        )
    ):
        p_left, p_right = ordered_comparison_periods(text, periods)
        if (
            tree is None
            or tree.op != "subtract"
            or not isinstance(tree.args[0], str)
            or not isinstance(tree.args[1], str)
        ):
            return failed(
                "Inter-year comparison must subtract the two period operands."
            )
        left = facts_by_id.get(tree.args[0])
        right = facts_by_id.get(tree.args[1])
        if (
            left is None
            or right is None
            or getattr(left, "metric_normalized", None) != matched_metrics[0]
            or getattr(right, "metric_normalized", None) != matched_metrics[0]
            or getattr(left, "period", None) != p_left
            or getattr(right, "period", None) != p_right
        ):
            return failed(
                "Comparison operands do not match the requested metric or direction."
            )
        return Check(
            "scope",
            True,
            "Comparison metric, period direction, and note match the question.",
        )

    # 5. Component sum
    if (
        len(matched_metrics) >= 2
        and len(periods) == 1
        and re.search(r"\b(?:plus|sum|combined|total|and)\b", text)
    ):
        p = periods[0]
        flat = _flatten_disclosure_add(tree) if tree else None
        if flat is None or len(flat) != len(matched_metrics):
            return failed(
                "Component sum must add all requested components without omission or extras."
            )
        picked = [facts_by_id.get(fid) for fid in flat]
        if any(x is None or getattr(x, "period", None) != p for x in picked) or {
            getattr(x, "metric_normalized", None) for x in picked
        } != set(matched_metrics):
            return failed(
                "Component sum operands do not match the exact requested components and period."
            )
        return Check(
            "scope",
            True,
            "Component sum operands, subtotal semantics, and period match the question.",
        )

    # 6. Single footnote lookup
    if (
        len(matched_metrics) == 1
        and len(periods) == 1
        and formula is None
        and len(facts) == 1
    ):
        f = facts[0]
        if (
            getattr(f, "source_kind", "statement") == "footnote"
            and getattr(f, "metric_normalized", None) == matched_metrics[0]
            and getattr(f, "period", None) == periods[0]
        ):
            return Check(
                "scope",
                True,
                "Company, note, metric, and period match the disclosure lookup.",
            )

    # 7. General note-table lookup (verified independently by note, period, and row tokens)
    if (
        note_req
        and len(periods) == 1
        and formula is None
        and len(facts) == 1
        and not re.search(r"\b(?:what\s+percent(?:age)?\s+of|ratio|margin)\b", text)
    ):
        f = facts[0]
        row_lbl = getattr(f, "row_label", None) or getattr(f, "metric_raw", "")
        sub_lbl = getattr(f, "subsection_title", None) or ""
        note_t = getattr(f, "note_title", None) or ""
        row_toks = {
            t
            for t in normalize(row_lbl).split()
            if len(t) >= 3
            and t not in {"the", "and", "for", "with", "from", "year", "years"}
        }
        all_toks = set(normalize(f"{row_lbl} {sub_lbl} {note_t}").split())
        q_content = {
            t
            for t in q_toks
            if len(t) >= 3 and t not in {"note", note_req.lower()} and not t.isdigit()
        }
        if (
            getattr(f, "source_kind", "statement") == "footnote"
            and getattr(f, "note_number", None) == note_req
            and getattr(f, "period", None) == periods[0]
            and (
                len(q_content & row_toks) >= 2
                or (len(q_content & row_toks) >= 1 and len(q_content & all_toks) >= 2)
            )
            and len(row_toks - q_content) <= 2
        ):
            return Check(
                "scope",
                True,
                "Company, requested note, row label, and period match the disclosure lookup.",
            )

    return failed(
        "The disclosure calculation or operands do not match an independently verified question family."
    )
