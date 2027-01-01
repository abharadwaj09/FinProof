"""Deterministic multi-hop financial formula families and explicit semantics."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .expression import ConstNode, ExprNode, LeafRef, has_double_counting

_YEAR = re.compile(r"\b(?:fy\s*)?((?:19|20)\d\d)\b")

BALANCE_STOCK_METRICS = frozenset(
    {
        "cash",
        "current_securities",
        "noncurrent_securities",
        "receivables",
        "inventory",
        "prepaid_expenses",
        "current_assets",
        "noncurrent_assets",
        "ppe",
        "total_assets",
        "payables",
        "current_debt",
        "noncurrent_debt",
        "commercial_paper",
        "short_term_borrowings",
        "lease_liabilities",
        "total_debt",
        "current_liabilities",
        "noncurrent_liabilities",
        "total_liabilities",
        "retained_earnings",
        "equity",
        "liabilities_and_equity",
        "vendor_non_trade_receivables",
        "other_current_assets",
        "intangible_assets",
        "other_noncurrent_assets",
        "other_current_liabilities",
        "deferred_revenue",
        "other_noncurrent_liabilities",
        "accumulated_other_comprehensive_income_loss",
        "common_stock_and_additional_paid_in_capital",
    }
)

FLOW_STATEMENTS = {"income", "cash_flow"}

MULTIHOP_CONCEPT = re.compile(
    r"\b(?:"
    r"free cash flow|fcf|working capital|net debt|net term debt|term debt|total debt|"
    r"debt[- ]to[- ]equity|debt equity|current ratio|quick ratio|acid[- ]test ratio|"
    r"(?:current\s+)?marketable securities|(?:current\s+)?short[- ]term investments|"
    r"gross profit margin|operating profit margin|net profit margin|"
    r"gross margin|operating margin|net margin"
    r")\b"
)

AVERAGE_WORDS = re.compile(r"\b(?:average|mean)\b")
SUM_WORDS = re.compile(r"\b(?:sum|combined|total|plus|together|combine)\b")
CHANGE_WORDS = re.compile(
    r"\b(?:change|changed|difference|minus|rise|rose|increase|increased|decrease|decreased|decline|declined|fall|fell)\b"
)
PERCENT_WORDS = re.compile(r"\b(?:percent|percentage|growth|grew|yoy)\b")
RATIO_WORDS = re.compile(r"\b(?:ratio|divided by)\b")
MARGIN_WORDS = re.compile(
    r"\b(?:margin|as a percentage of|as a percent of|as a share of|percent of)\b"
)
PP_WORDS = re.compile(r"\b(?:percentage points?|basis points?|bps|pp)\b")


@dataclass(frozen=True)
class MultiHopPlan:
    family: str
    metrics: list[str]
    periods: list[str]
    expression: ExprNode | None = None
    needs_clarification: bool = False
    reason: str | None = None
    definition_note: str | None = None


# Match complete named metrics. Payable days and cash conversion cycle have
# competing denominator conventions, so do not pick one silently.
WORKING_CAPITAL_DAY_CONCEPTS = {
    "days_inventory_outstanding": re.compile(
        r"\b(?:days inventory outstanding|inventory days|dio)\b"
    ),
    "days_sales_outstanding": re.compile(
        r"\b(?:days sales outstanding|receivable days|dso)\b"
    ),
    "days_payable_outstanding": re.compile(
        r"\b(?:days payable outstanding|payable days|dpo)\b"
    ),
    "cash_conversion_cycle": re.compile(r"\b(?:cash conversion cycle|ccc)\b"),
}
WORKING_CAPITAL_DAY_FAMILIES = frozenset(WORKING_CAPITAL_DAY_CONCEPTS)
OPERATING_CASH_FLOW_RATIO = "operating_cash_flow_ratio"
# Annual stock/flow ratios with a preceding balance endpoint. A turnover
# question never uses a closing balance silently. ROA requires an explicit
# numerator/denominator definition because accounting variants exist.
# Fixed-asset turnover is intentionally deferred until structured gross/net
# PP&E metadata is available from extraction.
_AVERAGE_BALANCE_SPECS = {
    "inventory_turnover": (
        r"inventory turnover(?: ratio)?",
        r"(?:cogs|cost of goods sold|cost of sales|cost of revenue)",
        r"average inventor(?:y|ies)",
        "cost_of_revenue",
        "inventory",
        "ratio",
        "Annual cost of revenue divided by average opening and closing inventories.",
    ),
    "return_on_assets": (
        r"return on (?:total )?assets",
        r"(?:net income|net earnings|net profit)",
        r"average total assets",
        "net_income",
        "total_assets",
        "margin",
        "Annual net income divided by average opening and closing total assets, expressed as a percentage.",
    ),
}
AVERAGE_BALANCE_RATIO_FAMILIES = frozenset(_AVERAGE_BALANCE_SPECS)
_AVERAGE_BALANCE_NAMES = {
    family: re.compile(rf"\b{spec[0]}\b")
    for family, spec in _AVERAGE_BALANCE_SPECS.items()
}
_AVERAGE_BALANCE_DEFINITIONS = {
    family: re.compile(rf"\b{spec[1]} (?:divided by|over) {spec[2]}\b")
    for family, spec in _AVERAGE_BALANCE_SPECS.items()
}
_AVERAGE_BALANCE_SLASH = {
    family: re.compile(rf"\b({spec[1]})\s*/\s*({spec[2]})\b", re.IGNORECASE)
    for family, spec in _AVERAGE_BALANCE_SPECS.items()
}
DETERMINISTIC_FORMULA_FAMILIES = (
    WORKING_CAPITAL_DAY_FAMILIES
    | {OPERATING_CASH_FLOW_RATIO}
    | AVERAGE_BALANCE_RATIO_FAMILIES
)
_OCF_RATIO_NAME = re.compile(r"\boperating cash flow ratio\b")
_OCF_NUMERATOR = (
    r"(?:operating cash flows?|cash flows? from operations|cash from operations|"
    r"net cash (?:provided by|from) operating activities)"
)
_OCF_RATIO_DEFINITION = re.compile(
    rf"\b{_OCF_NUMERATOR} (?:divided by|over) (?:total )?current liabilities\b"
)
_OCF_RATIO_SLASH = re.compile(
    rf"\b({_OCF_NUMERATOR})\s*/\s*((?:total )?current liabilities)\b",
    re.IGNORECASE,
)


def normalize_ratio_slash(question: str) -> str:
    """Preserve explicit division through the punctuation-stripping normalizer."""
    if re.search(r"\boperating\s+cash\s+flow\s+ratio\b", question, re.IGNORECASE):
        return _OCF_RATIO_SLASH.sub(r"\1 divided by \2", question)
    normalized = " ".join(re.findall(r"[a-z0-9]+", question.casefold()))
    for family, name_pattern in _AVERAGE_BALANCE_NAMES.items():
        if name_pattern.search(normalized):
            return _AVERAGE_BALANCE_SLASH[family].sub(r"\1 divided by \2", question)
    return question


def strip_operating_cash_flow_ratio_phrases(text: str) -> str:
    if not _OCF_RATIO_NAME.search(text):
        return text
    if _OCF_RATIO_DEFINITION.search(text):
        text = re.sub(r"\bplease utilize information\b", "please use information", text)
    return _OCF_RATIO_DEFINITION.sub(" ", _OCF_RATIO_NAME.sub(" ", text))


def _plan_operating_cash_flow_ratio(
    question: str,
    text: str,
    metrics: list[str],
    periods: list[str],
    catalog_metrics: set[str],
    catalog_periods: tuple[str, ...],
) -> MultiHopPlan | None:
    if not _OCF_RATIO_NAME.search(text):
        return None
    expected = ["operating_cash_flow", "current_liabilities"]

    def clarify(reason: str) -> MultiHopPlan:
        return MultiHopPlan(
            OPERATING_CASH_FLOW_RATIO,
            expected,
            periods,
            needs_clarification=True,
            reason=reason,
        )

    if (
        len(_OCF_RATIO_DEFINITION.findall(text)) != 1
        or metrics
        or MULTIHOP_CONCEPT.search(text)
        or any(p.search(text) for p in WORKING_CAPITAL_DAY_CONCEPTS.values())
        or re.search(r"[+*/÷×=]", normalize_ratio_slash(question))
        or AVERAGE_WORDS.search(text)
        or CHANGE_WORDS.search(text)
        or PERCENT_WORDS.search(text)
        or "%" in question
        or re.search(
            r"\b(?:opening|beginning|quarter\w*|q[1-4]|monthly|"
            r"trailing|annualized|compared?|excluding|including|"
            r"plus|minus|times|multiplied|or|adjusted|not|instead|less|"
            r"subtract|add|half|double|negative|inverse|reciprocal)\b",
            text,
        )
    ):
        return clarify(
            "Specify operating cash flow divided by total current liabilities "
            "at fiscal year end, without other adjustments."
        )
    if len(periods) != 1 or periods[0] not in catalog_periods:
        return clarify(
            "Choose one reported fiscal year for the operating cash flow ratio."
        )
    if not set(expected).issubset(catalog_metrics):
        return clarify(
            "The filing must contain operating cash flow and total current liabilities."
        )
    period = periods[0]
    return MultiHopPlan(
        OPERATING_CASH_FLOW_RATIO,
        expected,
        periods,
        expression=ExprNode(
            op="ratio",
            args=[
                LeafRef(
                    metric="operating_cash_flow", period=period, statement="cash_flow"
                ),
                LeafRef(
                    metric="current_liabilities", period=period, statement="balance"
                ),
            ],
        ),
        definition_note="Annual operating cash flow divided by total current liabilities at fiscal year end.",
    )


def strip_average_balance_ratio_phrases(text: str) -> str:
    """Remove closed formula names/definitions but never unfamiliar qualifiers."""
    for family, name in _AVERAGE_BALANCE_NAMES.items():
        if name.search(text):
            text = _AVERAGE_BALANCE_DEFINITIONS[family].sub(" ", name.sub(" ", text))
    return text


def _plan_average_balance_ratio(
    question: str,
    text: str,
    metrics: list[str],
    periods: list[str],
    catalog_metrics: set[str],
    catalog_periods: tuple[str, ...],
) -> MultiHopPlan | None:
    named = [
        family for family, name in _AVERAGE_BALANCE_NAMES.items() if name.search(text)
    ]
    if not named:
        return None
    family = named[0]
    _, _, _, flow, stock, operation, note = _AVERAGE_BALANCE_SPECS[family]
    expected = [flow, stock]

    def clarify(reason: str) -> MultiHopPlan:
        return MultiHopPlan(
            family, expected, periods, needs_clarification=True, reason=reason
        )

    definitions = _AVERAGE_BALANCE_DEFINITIONS[family].findall(text)
    remainder = strip_average_balance_ratio_phrases(text)
    # Bare inventory turnover has the conventional COGS / average inventory
    # definition. The other two definitions must be explicit, not inferred.
    if (
        len(named) != 1
        or len(definitions) > 1
        or (not definitions and family != "inventory_turnover")
        or metrics
        or MULTIHOP_CONCEPT.search(remainder)
        or _OCF_RATIO_NAME.search(remainder)
        or any(p.search(remainder) for p in WORKING_CAPITAL_DAY_CONCEPTS.values())
        or re.search(r"[+*=]", question)
        or re.search(r"\b\d+\b", _YEAR.sub(" ", remainder))
        or re.search(
            r"\b(?:average|mean|divided|over|opening|beginning|closing|ending|"
            r"quarter\w*|q[1-4]|monthly|trailing|annualized|compared?|"
            r"excluding|including|plus|minus|times|multiplied|or|adjusted|"
            r"not|instead|less|subtract|add|half|double|negative|inverse|"
            r"reciprocal|days|growth|change|difference|increase|decrease|"
            r"reported|gross|segment| usd |dollars?|millions?|billions?)\b",
            remainder,
        )
        or (
            operation == "ratio"
            and (
                "%" in question
                or PERCENT_WORDS.search(remainder)
                or re.search(r"\bpercents?\b|\bpercentages?\b", remainder)
            )
        )
        or (
            operation == "margin"
            and re.search(r"\b(?:as (?:a )?ratio|in units? of ratio)\b", remainder)
        )
        or re.search(
            r"\b(?:in (?:units? of )?(?:usd|eur|gbp|inr|dollars?|millions?|billions?|thousands?|currency))\b",
            remainder,
        )
        or len(re.findall(r"/", question)) > 1
        or ("/" in question and not definitions)
    ):
        return clarify("Specify one annual calculation with this definition: " + note)
    if len(periods) != 1:
        return clarify("Choose one fiscal year for the annual calculation.")
    period = periods[0]
    opening = f"FY{int(period[2:]) - 1}"
    if period not in catalog_periods or opening not in catalog_periods:
        return clarify(
            "Both the requested year and preceding annual balance period must be available."
        )
    if not set(expected).issubset(catalog_metrics):
        return clarify(
            "The requested annual income-statement flow and balance-sheet stocks are unavailable."
        )
    return MultiHopPlan(
        family,
        expected,
        [period, opening],
        expression=ExprNode(
            op=operation,
            args=[
                LeafRef(metric=flow, period=period, statement="income"),
                ExprNode(
                    op="average",
                    args=[
                        LeafRef(metric=stock, period=opening, statement="balance"),
                        LeafRef(metric=stock, period=period, statement="balance"),
                    ],
                ),
            ],
        ),
        definition_note=note,
    )


_DAY_SCOPE_PHRASES = re.compile(
    r"\b(?:estimated purchases|purchases estimate|"
    r"(?:(?:360|365)\s+days?)(?:\s+(?:basis|convention|year))?|"
    r"cogs|cost of goods sold|cost of sales|cost of revenue|as denominator for)\b"
)


def strip_working_capital_day_phrases(text: str) -> str:
    """Recognize these scoped financial phrases only in a named day metric."""
    if not any(p.search(text) for p in WORKING_CAPITAL_DAY_CONCEPTS.values()):
        return text
    return _DAY_SCOPE_PHRASES.sub(" ", strip_working_capital_day_concepts(text))


def strip_working_capital_day_concepts(text: str) -> str:
    for pattern in WORKING_CAPITAL_DAY_CONCEPTS.values():
        text = pattern.sub(" ", text)
    return text


def _plan_working_capital_days(
    text: str,
    metrics: list[str],
    periods: list[str],
    catalog_metrics: set[str],
    catalog_periods: tuple[str, ...],
) -> MultiHopPlan | None:
    families = [
        name
        for name, pattern in WORKING_CAPITAL_DAY_CONCEPTS.items()
        if pattern.search(text)
    ]
    if not families:
        return None
    # The DPO qualifier is expected in an explicit CCC denominator convention.
    family = (
        "cash_conversion_cycle" if "cash_conversion_cycle" in families else families[0]
    )
    needs_payable = family in {"cash_conversion_cycle", "days_payable_outstanding"}
    expected = {
        "cash_conversion_cycle": {
            "inventory",
            "receivables",
            "payables",
            "revenue",
            "cost_of_revenue",
        },
        "days_inventory_outstanding": {"inventory", "cost_of_revenue"},
        "days_sales_outstanding": {"receivables", "revenue"},
        "days_payable_outstanding": {"payables", "cost_of_revenue"},
    }[family]

    def clarify(reason: str) -> MultiHopPlan:
        return MultiHopPlan(
            family=family,
            metrics=sorted(expected),
            periods=periods,
            needs_clarification=True,
            reason=reason,
        )

    if set(families) - {family, "days_payable_outstanding"} or (
        len(families) > 1 and family != "cash_conversion_cycle"
    ):
        return clarify("Which single annual day metric should I calculate?")
    if re.search(
        r"\b(?:compare|comparison|growth|change|quarter\w*|q[1-4]|monthly|"
        r"actual days|calendar days|credit sales|reported purchases|"
        r"closing balance only|ending balance only)\b",
        text,
    ):
        return clarify(
            "Only single-year calculations using annual flows and opening/closing balance averages are supported."
        )
    if "reported" in text.split() and not re.search(
        r"\b(?:calculate|compute|derive)\b", text
    ):
        return clarify(
            "Do you want a calculated annual measure or a reported line item?"
        )
    if len(periods) != 1:
        return clarify("Which single fiscal year should I calculate?")
    p = periods[0]
    opening = f"FY{int(p[2:]) - 1}"
    if p not in catalog_periods or opening not in catalog_periods:
        return clarify(
            "The requested fiscal year and its preceding annual balance period must both be available."
        )

    bases = set(re.findall(r"\b(\d{2,3})\b", text))
    if len(bases) > 1 or bases - {"360", "365"}:
        return clarify("Which day-count basis should I use: 360 or 365 days?")
    basis = next(iter(bases), "365")
    purchase = bool(re.search(r"\b(?:estimated purchases|purchases estimate)\b", text))
    cogs = r"(?:cogs|cost of goods sold|cost of sales|cost of revenue)"
    cost_basis = bool(
        re.search(
            rf"\b{cogs}\s+(?:for|as denominator for)\s+(?:dpo|payable days|days payable outstanding)\b",
            text,
        )
        or (
            family == "days_payable_outstanding"
            and re.search(rf"\b(?:using|use|based on)\s+{cogs}\b", text)
        )
    )
    if family == "days_sales_outstanding" and re.search(rf"\b{cogs}\b", text):
        return clarify("Receivable days require the matching annual revenue flow.")
    if purchase and re.search(rf"\b{cogs}\b", text):
        return clarify(
            "Specify only one payable-days denominator: estimated purchases or cost of revenue."
        )
    if needs_payable and (purchase == cost_basis):
        return clarify(
            "Should payable days use estimated purchases (cost of revenue plus inventory movement) or cost of revenue directly?"
        )
    if not needs_payable and re.search(r"\bpurchases\b", text):
        return clarify("Purchases are not a supported denominator for this day metric.")
    if needs_payable and purchase:
        expected.add("inventory")
    if set(metrics) - expected:
        return clarify(
            "The requested metric or qualifier does not match this annual day calculation."
        )
    missing = sorted(expected - catalog_metrics)
    if missing:
        return clarify(
            "Missing required extracted metrics: " + ", ".join(missing) + "."
        )

    def stock(metric: str, period: str) -> LeafRef:
        return LeafRef(metric=metric, period=period, statement="balance")

    def avg(metric: str) -> ExprNode:
        return ExprNode(op="average", args=[stock(metric, opening), stock(metric, p)])

    def flow(metric: str) -> LeafRef:
        return LeafRef(metric=metric, period=p, statement="income")

    def days(numerator: ExprNode, denominator: LeafRef | ExprNode) -> ExprNode:
        return ExprNode(
            op="multiply",
            args=[
                ConstNode(value=basis, unit="days"),
                ExprNode(op="ratio", args=[numerator, denominator]),
            ],
        )

    cost = flow("cost_of_revenue")
    payable_denominator: LeafRef | ExprNode = cost
    if purchase:
        payable_denominator = ExprNode(
            op="add",
            args=[
                cost,
                ExprNode(
                    op="subtract",
                    args=[stock("inventory", p), stock("inventory", opening)],
                ),
            ],
        )
    if family == "days_inventory_outstanding":
        expression = days(avg("inventory"), cost)
    elif family == "days_sales_outstanding":
        expression = days(avg("receivables"), flow("revenue"))
    elif family == "days_payable_outstanding":
        expression = days(avg("payables"), payable_denominator)
    else:
        expression = ExprNode(
            op="subtract",
            args=[
                ExprNode(
                    op="add",
                    args=[
                        days(avg("inventory"), cost),
                        days(avg("receivables"), flow("revenue")),
                    ],
                ),
                days(avg("payables"), payable_denominator),
            ],
        )
    convention = f"{basis}-day convention" + ("" if bases else " (default)")
    note = f"{convention}; average of opening and closing annual balances."
    if family in {"cash_conversion_cycle", "days_sales_outstanding"}:
        note += " Receivable days use reported total revenue."
    if needs_payable:
        note += (
            " Payable days use estimated purchases (cost of revenue + closing inventory - opening inventory), not a reported purchases line."
            if purchase
            else " Payable days use cost of revenue directly."
        )
    return MultiHopPlan(
        family=family,
        metrics=sorted(expected),
        periods=[p, opening],
        expression=expression,
        definition_note=note,
    )


def _add_chain(nodes: list[ExprNode | LeafRef]) -> ExprNode:
    expr: ExprNode | LeafRef = nodes[0]
    for item in nodes[1:]:
        expr = ExprNode(op="add", args=[expr, item])
    assert isinstance(expr, ExprNode)
    return expr


def ordered_comparison_periods(text: str, p_pair: list[str]) -> tuple[str, str]:
    """Return (left_period, right_period) for left - right subtraction."""
    years = ["FY" + y for y in _YEAR.findall(text)]
    if len(years) >= 2:
        a, b = years[0], years[1]
        if a != b:
            if re.search(rf"\b{a.lower()}|\b{a[2:]}\s+minus\b", text) and re.search(
                rf"\bminus\s+(?:fy\s*)?{b[2:]}\b", text
            ):
                return a, b
            if re.search(
                rf"\bfrom\s+(?:fy\s*)?{a[2:]}\s+to\s+(?:fy\s*)?{b[2:]}\b", text
            ):
                # Change from A to B = B - A (negative when going from higher A to lower B).
                return b, a
            if re.search(
                rf"\bsubtract\s+(?:fy\s*)?{b[2:]}\s+from\s+(?:fy\s*)?{a[2:]}\b", text
            ):
                return a, b
    ordered = sorted(p_pair, reverse=True)
    return ordered[0], ordered[1]


def _period_range(text: str, periods: list[str]) -> tuple[list[str], str | None]:
    if len(periods) == 2 and re.search(
        r"\b(?:from|between)\s+(?:fy\s*)?(?:19|20)\d\d\s+(?:to|and|through)\s+(?:fy\s*)?(?:19|20)\d\d\b"
        r"|\b(?:fy\s*)?(?:19|20)\d\d\s*[-–]\s*(?:fy\s*)?(?:19|20)\d\d\b",
        text,
    ):
        y0, y1 = sorted(int(p[2:]) for p in periods)
        if y1 - y0 > 5:
            return (
                periods,
                "Multi-year ranges support at most 6 consecutive fiscal years.",
            )
        if 1 <= y1 - y0 <= 5:
            return [f"FY{y}" for y in range(y0, y1 + 1)], None
    return periods, None


def _debt_expr(
    text: str, period: str, catalog_metrics: set[str]
) -> tuple[ExprNode | LeafRef | None, list[str], str | None]:
    if re.search(r"\bleases?\b", text) and "lease_liabilities" not in catalog_metrics:
        return (
            None,
            [],
            "Lease liabilities are not separately extracted on the primary balance sheet in this filing.",
        )

    term_only = bool(
        re.search(
            r"\b(?:term debt|net term debt|excluding commercial paper|without commercial paper)\b",
            text,
        )
    )
    include_cp = bool(
        re.search(r"\b(?:with|including|plus)\s+commercial paper\b", text)
    )
    has_total_debt = "total_debt" in catalog_metrics
    has_cur = "current_debt" in catalog_metrics
    has_non = "noncurrent_debt" in catalog_metrics
    has_cp = "commercial_paper" in catalog_metrics

    if has_total_debt:
        if term_only:
            if has_cur and has_non:
                parts = ["current_debt", "noncurrent_debt"]
                nodes: list[ExprNode | LeafRef] = [
                    LeafRef(metric=m, period=period, statement="balance") for m in parts
                ]
                return (
                    _add_chain(nodes),
                    parts,
                    "term debt (current + non-current term debt)",
                )
            return (
                None,
                [],
                "Debt is reported only as total debt; cannot isolate term debt excluding commercial paper.",
            )
        if include_cp and has_cp:
            return (
                None,
                [],
                "Total debt and commercial paper are both present; clarify whether total debt already includes commercial paper.",
            )
        return (
            LeafRef(metric="total_debt", period=period, statement="balance"),
            ["total_debt"],
            "reported total debt",
        )

    if not has_cur and not has_non:
        return (
            None,
            [],
            "Short-term and long-term debt line items are unavailable in this filing. Total liabilities cannot be substituted for debt.",
        )
    if not (has_cur and has_non):
        missing = (
            "short-term/current debt" if not has_cur else "long-term/non-current debt"
        )
        return (
            None,
            [],
            f"Incomplete borrowing coverage: {missing} is not extracted and cannot be assumed zero.",
        )
    if include_cp and not has_cp:
        return (
            None,
            [],
            "Commercial paper is not reported as a separate borrowing component in this filing.",
        )

    parts = ["current_debt", "noncurrent_debt"]
    if has_cp and not term_only:
        parts.append("commercial_paper")

    if "short_term_borrowings" in catalog_metrics and not term_only:
        parts.append("short_term_borrowings")

    nodes = [
        LeafRef(kind="leaf", metric=m, period=period, statement="balance")
        for m in parts
    ]
    if parts == ["current_debt", "noncurrent_debt"]:
        desc = (
            "current + non-current term debt (excluding commercial paper)"
            if term_only and has_cp
            else "extracted term-debt subtotal (current + non-current term debt; no separate commercial paper or short-term borrowings line extracted)"
        )
    else:
        desc = " + ".join(
            {
                "current_debt": "current term debt",
                "noncurrent_debt": "non-current term debt",
                "commercial_paper": "commercial paper",
                "short_term_borrowings": "short-term borrowings",
            }.get(p, p.replace("_", " "))
            for p in parts
        )
    return _add_chain(nodes), parts, desc


def plan_multihop(
    question: str,
    text: str,
    intent_text: str,
    metrics: list[str],
    periods: list[str],
    catalog_metrics_tuple: tuple[str, ...],
    catalog_periods: tuple[str, ...],
) -> MultiHopPlan | None:
    catalog_metrics = set(catalog_metrics_tuple)
    average_plan = _plan_average_balance_ratio(
        question, text, metrics, periods, catalog_metrics, catalog_periods
    )
    if average_plan is not None:
        return average_plan
    ocf_plan = _plan_operating_cash_flow_ratio(
        question, text, metrics, periods, catalog_metrics, catalog_periods
    )
    if ocf_plan is not None:
        return ocf_plan
    day_plan = _plan_working_capital_days(
        text, metrics, periods, catalog_metrics, catalog_periods
    )
    if day_plan is not None:
        return day_plan
    include_mkt = bool(
        re.search(
            r"\b(?:with|including|plus)\s+(?:current\s+)?(?:marketable securities|short[- ]term investments)\b",
            text,
        )
    )
    exclude_mkt = bool(
        re.search(
            r"\b(?:excluding|without)\s+(?:current\s+)?(?:marketable securities|short[- ]term investments)\b",
            text,
        )
    )

    # 1. Margin change across two fiscal years: e.g. "change in gross margin between FY2025 and FY2026"
    margin_target = re.search(
        r"\b(gross profit margin|operating profit margin|net profit margin|gross margin|operating margin|net margin)\b",
        text,
    )
    if margin_target and CHANGE_WORDS.search(text) and not AVERAGE_WORDS.search(text):
        phrase = margin_target.group(1)
        num_metric = (
            "gross_profit"
            if "gross" in phrase
            else "operating_income"
            if "operating" in phrase
            else "net_income"
        )
        if not periods:
            return MultiHopPlan(
                family="margin_change",
                metrics=[num_metric, "revenue"],
                periods=[],
                needs_clarification=True,
                reason=(
                    "Which two fiscal years do you want to compare? Choose from "
                    + ", ".join(catalog_periods)
                    + "."
                    if catalog_periods
                    else "No fiscal periods are available in this filing."
                ),
            )
        p_pair = list(periods)
        if len(p_pair) == 1 and len(_YEAR.findall(text)) < 2:
            p_pair.append(f"FY{int(p_pair[0][2:]) - 1}")
        if (
            ("%" in question or PERCENT_WORDS.search(text))
            and not PP_WORDS.search(text)
            and re.search(
                r"\b(?:percent(?:age)?\s+(?:change|growth|increase|decrease)|growth\s+rate|grew\s+by)\b",
                text,
            )
        ):
            return MultiHopPlan(
                family="margin_change",
                metrics=[num_metric, "revenue"],
                periods=p_pair[:2],
                needs_clarification=True,
                reason="Do you mean the percentage-point difference in margin (margin_1 - margin_0) or relative percentage growth?",
            )
        if len(p_pair) == 2:
            p_left, p_right = ordered_comparison_periods(text, p_pair)
            expr = ExprNode(
                op="subtract",
                args=[
                    ExprNode(
                        op="margin",
                        args=[
                            LeafRef(
                                metric=num_metric, period=p_left, statement="income"
                            ),
                            LeafRef(
                                metric="revenue", period=p_left, statement="income"
                            ),
                        ],
                    ),
                    ExprNode(
                        op="margin",
                        args=[
                            LeafRef(
                                metric=num_metric, period=p_right, statement="income"
                            ),
                            LeafRef(
                                metric="revenue", period=p_right, statement="income"
                            ),
                        ],
                    ),
                ],
            )
            return MultiHopPlan(
                family="margin_change",
                metrics=[num_metric, "revenue"],
                periods=[p_left, p_right],
                expression=expr,
                definition_note=f"Percentage-point difference ({p_left} margin minus {p_right} margin).",
            )

    # 2. Free Cash Flow (with optional change between periods or margin vs revenue)
    if re.search(r"\b(?:free cash flow|fcf)\b", text):
        if (
            "operating_cash_flow" not in catalog_metrics
            or "capex" not in catalog_metrics
        ):
            return MultiHopPlan(
                family="free_cash_flow",
                metrics=["operating_cash_flow", "capex"],
                periods=periods,
                needs_clarification=True,
                reason="Free cash flow requires operating cash flow and capital expenditure, which are not both available in this filing.",
            )
        if CHANGE_WORDS.search(text) and periods:
            p_pair = list(periods)
            if len(p_pair) == 1 and len(_YEAR.findall(text)) < 2:
                p_pair.append(f"FY{int(p_pair[0][2:]) - 1}")
            if len(p_pair) == 2:
                p_left, p_right = ordered_comparison_periods(text, p_pair)
                expr = ExprNode(
                    op="subtract",
                    args=[
                        ExprNode(
                            op="add",
                            args=[
                                LeafRef(
                                    metric="operating_cash_flow",
                                    period=p_left,
                                    statement="cash_flow",
                                    role="ocf",
                                ),
                                LeafRef(
                                    metric="capex",
                                    period=p_left,
                                    statement="cash_flow",
                                    role="capex",
                                ),
                            ],
                        ),
                        ExprNode(
                            op="add",
                            args=[
                                LeafRef(
                                    metric="operating_cash_flow",
                                    period=p_right,
                                    statement="cash_flow",
                                    role="ocf",
                                ),
                                LeafRef(
                                    metric="capex",
                                    period=p_right,
                                    statement="cash_flow",
                                    role="capex",
                                ),
                            ],
                        ),
                    ],
                )
                return MultiHopPlan(
                    family="free_cash_flow_change",
                    metrics=["operating_cash_flow", "capex"],
                    periods=[p_left, p_right],
                    expression=expr,
                )
        if (
            MARGIN_WORDS.search(text)
            or (RATIO_WORDS.search(text) and "revenue" in metrics)
        ) and len(periods) == 1:
            p = periods[0]
            op = (
                "ratio"
                if (RATIO_WORDS.search(text) and not MARGIN_WORDS.search(text))
                else "margin"
            )
            expr = ExprNode(
                op=op,
                args=[
                    ExprNode(
                        op="add",
                        args=[
                            LeafRef(
                                metric="operating_cash_flow",
                                period=p,
                                statement="cash_flow",
                                role="ocf",
                            ),
                            LeafRef(
                                metric="capex",
                                period=p,
                                statement="cash_flow",
                                role="capex",
                            ),
                        ],
                    ),
                    LeafRef(
                        metric="revenue",
                        period=p,
                        statement="income",
                        role="denominator",
                    ),
                ],
            )
            return MultiHopPlan(
                family="free_cash_flow_margin"
                if op == "margin"
                else "free_cash_flow_ratio",
                metrics=["operating_cash_flow", "capex", "revenue"],
                periods=[p],
                expression=expr,
            )
        if len(periods) == 1:
            p = periods[0]
            expr = ExprNode(
                op="add",
                args=[
                    LeafRef(
                        metric="operating_cash_flow",
                        period=p,
                        statement="cash_flow",
                        role="ocf",
                    ),
                    LeafRef(
                        metric="capex", period=p, statement="cash_flow", role="capex"
                    ),
                ],
            )
            return MultiHopPlan(
                family="free_cash_flow",
                metrics=["operating_cash_flow", "capex"],
                periods=[p],
                expression=expr,
            )

    # 3. Working capital & change in working capital
    if re.search(r"\bworking capital\b", text) and not re.search(
        r"\bworking capital ratio\b", text
    ):
        if (
            "current_assets" not in catalog_metrics
            or "current_liabilities" not in catalog_metrics
        ):
            return MultiHopPlan(
                family="working_capital",
                metrics=["current_assets", "current_liabilities"],
                periods=periods,
                needs_clarification=True,
                reason="Working capital requires total current assets and total current liabilities, which are not both present.",
            )
        if CHANGE_WORDS.search(text) and periods:
            p_pair = list(periods)
            if len(p_pair) == 1 and len(_YEAR.findall(text)) < 2:
                p_pair.append(f"FY{int(p_pair[0][2:]) - 1}")
            if len(p_pair) == 2:
                p_left, p_right = ordered_comparison_periods(text, p_pair)
                expr = ExprNode(
                    op="subtract",
                    args=[
                        ExprNode(
                            op="subtract",
                            args=[
                                LeafRef(
                                    metric="current_assets",
                                    period=p_left,
                                    statement="balance",
                                ),
                                LeafRef(
                                    metric="current_liabilities",
                                    period=p_left,
                                    statement="balance",
                                ),
                            ],
                        ),
                        ExprNode(
                            op="subtract",
                            args=[
                                LeafRef(
                                    metric="current_assets",
                                    period=p_right,
                                    statement="balance",
                                ),
                                LeafRef(
                                    metric="current_liabilities",
                                    period=p_right,
                                    statement="balance",
                                ),
                            ],
                        ),
                    ],
                )
                return MultiHopPlan(
                    family="working_capital_change",
                    metrics=["current_assets", "current_liabilities"],
                    periods=[p_left, p_right],
                    expression=expr,
                    definition_note="Defined as (current assets − current liabilities) delta between periods.",
                )
        if len(periods) == 1:
            p = periods[0]
            expr = ExprNode(
                op="subtract",
                args=[
                    LeafRef(metric="current_assets", period=p, statement="balance"),
                    LeafRef(
                        metric="current_liabilities", period=p, statement="balance"
                    ),
                ],
            )
            return MultiHopPlan(
                family="working_capital",
                metrics=["current_assets", "current_liabilities"],
                periods=[p],
                expression=expr,
                definition_note="Defined as total current assets minus total current liabilities.",
            )

    # 4. Net debt & total debt
    if (
        re.search(r"\b(?:net debt|net term debt|total debt)\b", text)
        and len(periods) == 1
    ):
        p = periods[0]
        is_net = bool(re.search(r"\bnet\s+(?:term\s+)?debt\b", text))
        debt_expr, debt_parts, debt_desc = _debt_expr(text, p, catalog_metrics)
        if debt_expr is None:
            return MultiHopPlan(
                family="net_debt" if is_net else "total_debt",
                metrics=[],
                periods=[p],
                needs_clarification=True,
                reason=debt_desc,
            )
        if not is_net:
            if isinstance(debt_expr, LeafRef):
                # Reported total_debt single fact should route cleanly as a standard lookup, or 1-step.
                return None
            return MultiHopPlan(
                family="total_debt",
                metrics=debt_parts,
                periods=[p],
                expression=debt_expr,
                definition_note=debt_desc,
            )
        if "cash" not in catalog_metrics:
            return MultiHopPlan(
                family="net_debt",
                metrics=debt_parts,
                periods=[p],
                needs_clarification=True,
                reason="Cash and cash equivalents are required for net debt and unavailable.",
            )
        cash_parts = ["cash"]
        cash_node: ExprNode | LeafRef = LeafRef(
            metric="cash", period=p, statement="balance"
        )
        if include_mkt:
            if "current_securities" not in catalog_metrics:
                return MultiHopPlan(
                    family="net_debt",
                    metrics=debt_parts + ["cash"],
                    periods=[p],
                    needs_clarification=True,
                    reason="Current marketable securities are not reported in this filing.",
                )
            cash_parts.append("current_securities")
            cash_node = ExprNode(
                op="add",
                args=[
                    cash_node,
                    LeafRef(metric="current_securities", period=p, statement="balance"),
                ],
            )
            cash_desc = "(cash and cash equivalents + current marketable securities)"
        else:
            cash_desc = (
                "cash and cash equivalents (excluding marketable securities)"
                if "current_securities" in catalog_metrics
                else "cash and cash equivalents"
            )
        debt_grp = (
            f"({debt_desc})"
            if " + " in debt_desc and not debt_desc.endswith(")")
            else debt_desc
        )
        return MultiHopPlan(
            family="net_debt",
            metrics=debt_parts + cash_parts,
            periods=[p],
            expression=ExprNode(op="subtract", args=[debt_expr, cash_node]),
            definition_note=f"{debt_grp} − {cash_desc}",
        )

    # 5. Debt-to-equity ratio
    if (
        re.search(
            r"\b(?:term\s+)?debt[- ]to[- ]equity(?:\s+ratio)?\b|\bdebt equity ratio\b",
            text,
        )
        and len(periods) == 1
    ):
        p = periods[0]
        if "total_liabilities" in metrics and "equity" in metrics:
            return MultiHopPlan(
                family="debt_to_equity",
                metrics=[],
                periods=periods,
                needs_clarification=True,
                reason="Total liabilities cannot be equated with debt for debt-to-equity.",
            )
        debt_expr, debt_parts, debt_desc = _debt_expr(text, p, catalog_metrics)
        if debt_expr is None:
            return MultiHopPlan(
                family="debt_to_equity",
                metrics=[],
                periods=[p],
                needs_clarification=True,
                reason=debt_desc,
            )
        if "equity" not in catalog_metrics:
            return MultiHopPlan(
                family="debt_to_equity",
                metrics=debt_parts,
                periods=[p],
                needs_clarification=True,
                reason="Total shareholders' equity is required and unavailable.",
            )
        debt_grp = (
            f"({debt_desc})"
            if " + " in debt_desc and not debt_desc.endswith(")")
            else debt_desc
        )
        return MultiHopPlan(
            family="debt_to_equity",
            metrics=debt_parts + ["equity"],
            periods=[p],
            expression=ExprNode(
                op="ratio",
                args=[
                    debt_expr,
                    LeafRef(metric="equity", period=p, statement="balance"),
                ],
            ),
            definition_note=f"{debt_grp} ÷ shareholders' equity",
        )

    # 6a. Current ratio (also called working capital ratio)
    if re.search(r"\b(?:current ratio|working capital ratio)\b", text):
        if len(periods) != 1:
            return MultiHopPlan(
                family="current_ratio",
                metrics=["current_assets", "current_liabilities"],
                periods=periods,
                needs_clarification=True,
                reason="Specify one fiscal period for the current (working capital) ratio.",
            )
        p = periods[0]
        if (
            "current_assets" not in catalog_metrics
            or "current_liabilities" not in catalog_metrics
        ):
            return MultiHopPlan(
                family="current_ratio",
                metrics=[],
                periods=[p],
                needs_clarification=True,
                reason="Total current assets and total current liabilities are both required for current ratio.",
            )
        return MultiHopPlan(
            family="current_ratio",
            metrics=["current_assets", "current_liabilities"],
            periods=[p],
            expression=ExprNode(
                op="ratio",
                args=[
                    LeafRef(metric="current_assets", period=p, statement="balance"),
                    LeafRef(
                        metric="current_liabilities", period=p, statement="balance"
                    ),
                ],
            ),
            definition_note="total current assets ÷ total current liabilities (working capital ratio)",
        )

    # 6. Quick ratio
    if re.search(r"\b(?:quick ratio|acid[- ]test ratio)\b", text) and len(periods) == 1:
        p = periods[0]
        if "current_liabilities" not in catalog_metrics:
            return MultiHopPlan(
                family="quick_ratio",
                metrics=[],
                periods=[p],
                needs_clarification=True,
                reason="Total current liabilities are required for quick ratio and unavailable.",
            )
        explicit_ca_inv = bool(
            re.search(
                r"\bcurrent assets (?:minus|less) inventor(?:y|ies)\b",
                text,
            )
        )
        if explicit_ca_inv:
            if (
                "current_assets" not in catalog_metrics
                or "inventory" not in catalog_metrics
            ):
                return MultiHopPlan(
                    family="quick_ratio",
                    metrics=[],
                    periods=[p],
                    needs_clarification=True,
                    reason="Current assets and inventories are both required for the requested quick ratio variant.",
                )
            return MultiHopPlan(
                family="quick_ratio",
                metrics=["current_assets", "inventory", "current_liabilities"],
                periods=[p],
                expression=ExprNode(
                    op="ratio",
                    args=[
                        ExprNode(
                            op="subtract",
                            args=[
                                LeafRef(
                                    metric="current_assets",
                                    period=p,
                                    statement="balance",
                                ),
                                LeafRef(
                                    metric="inventory",
                                    period=p,
                                    statement="balance",
                                ),
                            ],
                        ),
                        LeafRef(
                            metric="current_liabilities",
                            period=p,
                            statement="balance",
                        ),
                    ],
                ),
                definition_note="alternative (current assets − inventories) ÷ current liabilities (may include prepaid or non-quick assets)",
            )
        if "cash" not in catalog_metrics or "receivables" not in catalog_metrics:
            return MultiHopPlan(
                family="quick_ratio",
                metrics=[],
                periods=[p],
                needs_clarification=True,
                reason="Quick ratio requires cash and cash equivalents and accounts receivable, which are not both available.",
            )
        if include_mkt and "current_securities" not in catalog_metrics:
            return MultiHopPlan(
                family="quick_ratio",
                metrics=[],
                periods=[p],
                needs_clarification=True,
                reason="Current marketable securities are not reported in this filing; cannot compute quick ratio including marketable securities.",
            )
        cash_and_rec_only = exclude_mkt or bool(
            re.search(r"\bcash (?:and|plus) (?:accounts )?receivables?\b", text)
        )
        num_parts = ["cash"]
        if "current_securities" in catalog_metrics and not cash_and_rec_only:
            num_parts.append("current_securities")
        num_parts.append("receivables")
        num_expr = _add_chain(
            [LeafRef(metric=m, period=p, statement="balance") for m in num_parts]
        )
        parts_desc = " + ".join(
            {
                "cash": "cash",
                "current_securities": "current marketable securities",
                "receivables": "accounts receivable",
            }[m]
            for m in num_parts
        )
        extra_note = (
            " (component subtotal; no separate current marketable securities line extracted)"
            if "current_securities" not in catalog_metrics and not cash_and_rec_only
            else ""
        )
        return MultiHopPlan(
            family="quick_ratio",
            metrics=num_parts + ["current_liabilities"],
            periods=[p],
            expression=ExprNode(
                op="ratio",
                args=[
                    num_expr,
                    LeafRef(
                        metric="current_liabilities", period=p, statement="balance"
                    ),
                ],
            ),
            definition_note=f"({parts_desc}) ÷ current liabilities{extra_note}",
        )

    # 7. Single metric across 3+ periods (or explicit average/sum across 2+ periods)
    expanded_periods, range_err = _period_range(text, periods)
    if range_err and (
        AVERAGE_WORDS.search(text)
        or SUM_WORDS.search(intent_text)
        or re.search(r"\btotal\b", text)
    ):
        return MultiHopPlan(
            family="multi_year_total",
            metrics=metrics[:1],
            periods=periods,
            needs_clarification=True,
            reason=range_err,
        )
    if len(metrics) == 1 and len(expanded_periods) >= 2:
        m = metrics[0]
        if AVERAGE_WORDS.search(text):
            leaves = [LeafRef(metric=m, period=p) for p in sorted(expanded_periods)]
            return MultiHopPlan(
                family="average_metric",
                metrics=[m],
                periods=sorted(expanded_periods),
                expression=ExprNode(op="average", args=leaves),
            )
        if (
            (
                SUM_WORDS.search(intent_text)
                or (len(expanded_periods) >= 3 and re.search(r"\btotal\b", text))
            )
            and not CHANGE_WORDS.search(intent_text)
            and not PERCENT_WORDS.search(intent_text)
            and not RATIO_WORDS.search(intent_text)
            and not re.search(r"\bcagr\b", intent_text)
            and len(expanded_periods) >= 2
        ):
            if m in BALANCE_STOCK_METRICS:
                return MultiHopPlan(
                    family="multi_year_total",
                    metrics=[m],
                    periods=expanded_periods,
                    needs_clarification=True,
                    reason="Balance sheet items represent point-in-time positions and should not be summed across fiscal years. Ask for average or change instead.",
                )
            if m.startswith(("eps_", "shares_")):
                return MultiHopPlan(
                    family="multi_year_total",
                    metrics=[m],
                    periods=expanded_periods,
                    needs_clarification=True,
                    reason="Per-share and share-count metrics should not be summed across fiscal years. Ask for average instead.",
                )
            leaves = [LeafRef(metric=m, period=p) for p in sorted(expanded_periods)]
            return MultiHopPlan(
                family="multi_year_total",
                metrics=[m],
                periods=sorted(expanded_periods),
                expression=_add_chain(leaves),
            )

    # 8. Multi-metric sum, combined opex, and (A + B) as percentage/ratio of C
    if len(metrics) >= 2 and len(periods) == 1:
        p = periods[0]
        if has_double_counting(metrics):
            return MultiHopPlan(
                family="combined_component_sum",
                metrics=metrics,
                periods=periods,
                needs_clarification=True,
                reason="Cannot combine a total line item with one of its own sub-components (risk of double-counting).",
            )
        is_margin = bool(MARGIN_WORDS.search(text))
        is_ratio = bool(RATIO_WORDS.search(text)) and not is_margin
        if (
            len(metrics) == 2
            and is_margin
            and SUM_WORDS.search(intent_text)
            and "revenue" not in metrics
            and "revenue" in catalog_metrics
        ):
            metrics = [*metrics, "revenue"]
        if (
            len(metrics) == 3
            and (is_margin or is_ratio)
            and SUM_WORDS.search(intent_text)
        ):
            a, b, denom = metrics[:3]
            op = "margin" if is_margin else "ratio"
            family = (
                "opex_share_of_revenue"
                if {a, b}
                == {"research_and_development", "selling_general_administrative"}
                and denom == "revenue"
                else "combined_component_ratio"
            )
            return MultiHopPlan(
                family=family,
                metrics=[a, b, denom],
                periods=[p],
                expression=ExprNode(
                    op=op,
                    args=[
                        ExprNode(
                            op="add",
                            args=[
                                LeafRef(metric=a, period=p),
                                LeafRef(metric=b, period=p),
                            ],
                        ),
                        LeafRef(metric=denom, period=p),
                    ],
                ),
            )
        if (
            SUM_WORDS.search(intent_text)
            and not is_margin
            and not is_ratio
            and not CHANGE_WORDS.search(intent_text)
        ):
            leaves = [LeafRef(metric=m, period=p) for m in metrics]
            family = (
                "combined_opex"
                if set(metrics)
                == {"research_and_development", "selling_general_administrative"}
                else "combined_component_sum"
            )
            return MultiHopPlan(
                family=family,
                metrics=metrics,
                periods=[p],
                expression=_add_chain(leaves),
            )

    return None
