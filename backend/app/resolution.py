"""Map validated question metadata to a unique set of document-owned cells."""

import re
from dataclasses import dataclass
from datetime import timedelta

from .metrics import DASHES, normalize, taxonomy
from .models import Fact
from .question_parser.expression import ConstNode, ExprNode, LeafRef
from .question_parser.multihop import AVERAGE_BALANCE_RATIO_FAMILIES
from .question_parser.rules import STATEMENT, STATEMENTS, Parsed
from .question_parser.scope import scope_problem

# Match backend/app/verification/temporal.py: 52-week (364), ordinary (365),
# leap (366), and 53-week (371) annual fiscal periods.
_ANNUAL_PERIOD_DAYS = frozenset({364, 365, 366, 371})
_FY_LABEL = re.compile(r"^FY([0-9]{4})$")
_ROA_PARENT_NUMERATOR = re.compile(
    r"\b(?:attributable to|excluding noncontrolling|after noncontrolling|"
    r"parent(?:-attributable)? net income|common (?:shareholders|stockholders))\b"
)
_ROA_CONSOLIDATED_NCI_NUMERATOR = re.compile(
    r"\b(?:including noncontrolling|before noncontrolling|"
    r"total consolidated net income|net income before noncontrolling)\b"
)


def _roa_numerator_ambiguity_error(
    text: str, flow: Fact, rows: list[Fact]
) -> str | None:
    """Refuse ambiguous or mismatched ROA numerator when consolidated+NCI income coexists."""
    flow_metric = getattr(flow, "metric_normalized", None)
    if flow_metric not in {"net_income", "income_including_noncontrolling_interests"}:
        return None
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


def _is_roa_ast(parsed_expr, facts_list: list[Fact]) -> bool:
    if (
        parsed_expr is not None
        and getattr(parsed_expr, "op", None) == "margin"
        and len(getattr(parsed_expr, "args", ())) == 2
        and getattr(parsed_expr.args[1], "op", None) == "average"
    ):
        flows = [f for f in facts_list if f.statement == "income"]
        stocks = [f for f in facts_list if f.statement == "balance"]
        return (
            len(flows) == 1
            and len(stocks) == 2
            and flows[0].metric_normalized
            in {"net_income", "income_including_noncontrolling_interests"}
            and all(s.metric_normalized == "total_assets" for s in stocks)
        )
    return False


def _validate_average_balance_facts(
    facts_list: list[Fact],
    rows: list[Fact] | None = None,
    text: str = "",
    check_roa_numerator: bool = False,
) -> str | None:
    """Enforce annual continuity, positive non-dash average balances, and metadata alignment."""
    flows = [f for f in facts_list if f.statement == "income"]
    stocks = [f for f in facts_list if f.statement == "balance"]
    if len(flows) != 1 or len(stocks) != 2:
        return "Annual average-balance ratios require one income-statement flow and two annual balance-sheet stocks."
    flow = flows[0]
    if (
        not flow.value.is_finite()
        or flow.scale <= 0
        or flow.period_end_date is None
        or not _FY_LABEL.fullmatch(flow.period or "")
    ):
        return (
            "Annual flow operand must be finite with valid fiscal-year date metadata."
        )
    flow_ptype = getattr(flow, "period_type", None)
    if flow_ptype is not None and flow_ptype != "duration":
        return "Annual flow operand must represent a duration period."
    for s in stocks:
        if (
            not s.value.is_finite()
            or s.scale <= 0
            or s.value < 0
            or s.period_end_date is None
            or not _FY_LABEL.fullmatch(s.period or "")
        ):
            return "Positive annual balance-sheet endpoints with valid period-end dates are required."
        if (s.raw_text or "").strip() in DASHES:
            return "Ambiguous dash or missing balance-sheet value cannot be treated as zero."
        stock_ptype = getattr(s, "period_type", None)
        if stock_ptype is not None and stock_ptype != "instant":
            return "Balance-sheet stock operands must represent instant periods."
    opening, closing = sorted(stocks, key=lambda f: f.period_end_date)
    if opening.period_end_date >= closing.period_end_date:
        return "Opening and closing balance-sheet dates must be strictly increasing."
    open_yr = int(_FY_LABEL.fullmatch(opening.period).group(1))
    close_yr = int(_FY_LABEL.fullmatch(closing.period).group(1))
    if close_yr != open_yr + 1 or closing.period != flow.period:
        return "Opening and closing balances must be consecutive fiscal years aligned with the flow period."
    if flow.period_end_date != closing.period_end_date:
        return "Income-statement flow period-end date must match closing balance-sheet date."
    gap_days = (closing.period_end_date - opening.period_end_date).days
    if gap_days not in _ANNUAL_PERIOD_DAYS:
        return f"Non-annual balance interval ({gap_days} days); expected 52/53-week or calendar annual period."
    flow_start = getattr(flow, "period_start_date", None)
    if flow_start is not None and flow_start != opening.period_end_date + timedelta(
        days=1
    ):
        return "Annual flow start date does not immediately follow the opening balance date."
    if sum(s.value * s.scale for s in stocks) <= 0:
        return "Average balance-sheet denominator must be strictly positive."
    if check_roa_numerator and rows is not None:
        roa_err = _roa_numerator_ambiguity_error(text, flow, rows)
        if roa_err:
            return roa_err
    return None


@dataclass(frozen=True)
class Plan:
    ids: tuple[str, ...] = ()
    formula: str | None = None
    clarification: str | None = None
    definition_note: str | None = None


def inputs(parsed):
    metrics, years, op = parsed.metrics, parsed.periods, parsed.operation
    if op == "lookup" and len(metrics) == len(years) == 1:
        return [(metrics[0], years[0])]
    if (
        op in {"difference", "percent_change", "cagr"}
        and len(years) == 2
        and len(metrics) == 1
    ):
        ordered = sorted(years, reverse=op != "cagr")
        return [(metrics[0], y) for y in ordered]
    if (
        op in {"margin", "ratio", "difference"}
        and len(metrics) == 2
        and len(years) == 1
    ):
        return [(m, years[0]) for m in metrics]
    return []


def _match_fact(
    metric: str,
    year: str,
    rows: list[Fact],
    explicit: set[str],
    text: str,
    preferred_statement: str | None = None,
) -> tuple[Fact | None, str | None]:
    statements = (
        {preferred_statement}
        if preferred_statement
        else {s for s, items in taxonomy.items() if metric in items}
    )
    if explicit:
        statements &= explicit
    elif metric == "net_income" and not preferred_statement:
        # The cash-flow reconciliation repeats the income statement figure.
        statements = {"income"}
    matches = [
        f
        for f in rows
        if f.metric_normalized == metric
        and f.period == year
        and f.statement in statements
        and ("consolidated" not in text or f.scope == "consolidated")
    ]
    if not matches:
        return (
            None,
            f"No matching {metric.replace('_', ' ')} for {year} in this filing. Try another metric or fiscal year.",
        )
    if len(matches) > 1:
        return (
            None,
            "Several facts match. Which statement and scope do you mean?",
        )
    fact = matches[0]
    if not re.fullmatch(r"[A-Za-z0-9_-]+", fact.fact_id):
        return None, "Invalid fact reference. Re-extract the document."
    return fact, None


def _resolve_expression(
    parsed: Parsed, rows: list[Fact], explicit: set[str], text: str
) -> Plan:
    assert parsed.expression is not None
    bound: dict[tuple[str, str, str | None], Fact] = {}
    ordered_ids: list[str] = []
    fcf_note: str | None = None

    def compile_node(
        node: ExprNode | LeafRef | ConstNode,
    ) -> tuple[str | None, str | None]:
        nonlocal fcf_note
        if isinstance(node, ConstNode):
            return f"const({node.value},{node.unit})", None
        if isinstance(node, LeafRef):
            key = (node.metric, node.period, node.statement)
            if key not in bound:
                fact, err = _match_fact(
                    node.metric, node.period, rows, explicit, text, node.statement
                )
                if err:
                    return None, err
                assert fact is not None
                bound[key] = fact
                if fact.fact_id not in ordered_ids:
                    ordered_ids.append(fact.fact_id)
            return bound[key].fact_id, None

        child_exprs: list[str] = []
        for child in node.args:
            compiled, err = compile_node(child)
            if err:
                return None, err
            assert compiled is not None
            child_exprs.append(compiled)

        op = node.op
        if (
            parsed.family
            in {
                "free_cash_flow",
                "free_cash_flow_change",
                "free_cash_flow_margin",
                "free_cash_flow_ratio",
            }
            and op in {"add", "subtract"}
            and len(node.args) == 2
            and isinstance(node.args[0], LeafRef)
            and isinstance(node.args[1], LeafRef)
            and node.args[0].metric == "operating_cash_flow"
            and node.args[1].metric == "capex"
        ):
            capex_fact = bound[
                (node.args[1].metric, node.args[1].period, node.args[1].statement)
            ]
            if capex_fact.value <= 0:
                op = "add"
                fcf_note = "Free cash flow adds reported negative CapEx cash outflow (OCF + CapEx)."
            else:
                op = "subtract"
                fcf_note = (
                    "Free cash flow subtracts positive CapEx from operating cash flow."
                )
        return f"{op}({','.join(child_exprs)})", None

    formula, err = compile_node(parsed.expression)
    if err:
        return Plan(clarification=err)
    facts_list = list(bound.values())
    is_roa_shape = _is_roa_ast(parsed.expression, facts_list)
    if parsed.family in AVERAGE_BALANCE_RATIO_FAMILIES or is_roa_shape:
        avg_err = _validate_average_balance_facts(
            facts_list,
            rows=rows,
            text=text,
            check_roa_numerator=(parsed.family == "return_on_assets" or is_roa_shape),
        )
        if avg_err:
            return Plan(clarification=avg_err)
    by_metric = {f.metric_normalized: f for f in facts_list}
    if (
        "current_debt" in by_metric
        and "commercial_paper" in by_metric
        and "commercial paper" in by_metric["current_debt"].metric_raw.lower()
    ):
        return Plan(
            clarification="Current debt line already references commercial paper; cannot add commercial paper separately."
        )
    if "total_debt" in by_metric and any(
        m in by_metric for m in ("current_debt", "noncurrent_debt", "commercial_paper")
    ):
        return Plan(
            clarification="Cannot combine total debt with individual debt components."
        )
    # Completeness guard: never silently omit unmapped borrowing or marketable-securities
    # lines extracted from the balance sheet under the same fiscal period.
    used_ids = set(ordered_ids)
    used_periods = {f.period for f in facts_list}
    if (
        parsed.family in {"net_debt", "total_debt", "debt_to_equity"}
        and "total_debt" not in by_metric
    ):
        term_only = bool(
            re.search(
                r"\b(?:term debt|net term debt|excluding commercial paper|without commercial paper)\b",
                text,
            )
        )
        for row in rows:
            if (
                row.statement == "balance"
                and row.period in used_periods
                and row.fact_id not in used_ids
                and row.metric_normalized is None
            ):
                raw_low = row.metric_raw.lower()
                if (
                    re.search(
                        r"\b(?:commercial paper|short[- ]term borrowings?|short[- ]term debt|notes payable|loans payable|borrowings?|credit facilit(?:y|ies))\b",
                        raw_low,
                    )
                    and not term_only
                ) or (
                    re.search(
                        r"\blease liabilities\b|\boperating lease\b|\bfinance lease\b",
                        raw_low,
                    )
                    and re.search(r"\bleases?\b", text)
                ):
                    return Plan(
                        clarification=f"Balance sheet contains unmapped borrowing item '{row.metric_raw}'; cannot confirm complete debt total."
                    )
    if (
        parsed.family == "quick_ratio"
        and "current_securities" not in by_metric
        and not re.search(
            r"\b(?:excluding|without)\s+(?:current\s+)?(?:marketable securities|short[- ]term investments)\b|\bcurrent assets (?:minus|less) inventor",
            text,
        )
    ):
        for row in rows:
            if (
                row.statement == "balance"
                and row.period in used_periods
                and row.fact_id not in used_ids
                and row.metric_normalized is None
                and re.search(
                    r"\b(?:marketable securities|short[- ]term investments?)\b",
                    row.metric_raw.lower(),
                )
            ):
                return Plan(
                    clarification=f"Balance sheet contains unmapped liquid securities line '{row.metric_raw}'; cannot silently omit it from quick ratio."
                )
    if (
        len(
            {
                (
                    f.document_id,
                    f.company,
                    f.scope,
                    f.reporting_basis,
                    f.restated,
                )
                for f in facts_list
            }
        )
        != 1
    ):
        return Plan(clarification="Several facts match incompatible scopes or bases.")
    if len({f.currency for f in facts_list if f.currency}) > 1:
        return Plan(
            clarification="Selected facts use incompatible currencies. Currency conversion is unavailable."
        )
    return Plan(
        ids=tuple(ordered_ids),
        formula=formula,
        definition_note=parsed.definition_note or fcf_note,
    )


def resolve(question: str, parsed: Parsed, rows: list[Fact], company: str) -> Plan:
    if parsed.intent in {"clarification", "unsupported"}:
        return Plan(clarification=parsed.reason)
    text = normalize(question)
    problem = scope_problem(question, company, parsed.entity)
    if problem:
        return Plan(clarification=problem)
    explicit = {STATEMENTS[m[0]] for m in STATEMENT.finditer(text)}
    if (
        len(explicit) > 1
        and not (
            parsed.family == "operating_cash_flow_ratio"
            and explicit == {"cash_flow", "balance"}
            and parsed.expression is not None
        )
        and not (
            parsed.family in AVERAGE_BALANCE_RATIO_FAMILIES
            and explicit == {"income", "balance"}
            and parsed.expression is not None
        )
    ):
        return Plan(clarification="Which single statement should I use?")
    if parsed.operation == "multi_hop" and parsed.expression is not None:
        return _resolve_expression(parsed, rows, explicit, text)
    metrics, years, op = parsed.metrics, parsed.periods, parsed.operation
    if (
        op == "difference"
        and len(years) == 2
        and len(metrics) == 1
        and len(set(years)) == 2
    ):
        from .question_parser.multihop import ordered_comparison_periods

        p_left, p_right = ordered_comparison_periods(text, years)
        fact_l, err_l = _match_fact(metrics[0], p_left, rows, explicit, text)
        if err_l:
            return Plan(clarification=err_l)
        fact_r, err_r = _match_fact(metrics[0], p_right, rows, explicit, text)
        if err_r:
            return Plan(clarification=err_r)
        assert fact_l is not None and fact_r is not None
        return Plan(
            (fact_l.fact_id, fact_r.fact_id),
            f"subtract({fact_l.fact_id},{fact_r.fact_id})",
            definition_note=parsed.definition_note,
        )
    pairs = inputs(parsed)
    if not pairs:
        if parsed.operation in {"percent_change", "cagr", "difference"}:
            return Plan(
                clarification="Which metric and two different fiscal years should I compare?"
            )
        return Plan(
            clarification="Specify one metric for a lookup or two for a ratio or margin, and one fiscal year."
        )
    ids = []
    for metric, year in pairs:
        fact, err = _match_fact(metric, year, rows, explicit, text)
        if err:
            return Plan(clarification=err)
        assert fact is not None
        ids.append(fact.fact_id)
    if len(ids) == 1:
        return Plan(tuple(ids))
    op = "subtract" if parsed.operation == "difference" else parsed.operation
    return Plan(
        tuple(ids), f"{op}({ids[0]},{ids[1]})", definition_note=parsed.definition_note
    )
