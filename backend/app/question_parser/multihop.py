"""Deterministic multi-hop financial formula families and explicit semantics."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .expression import ExprNode, LeafRef, has_double_counting

_YEAR = re.compile(r"\b(?:fy\s*)?((?:19|20)\d\d)\b")

BALANCE_STOCK_METRICS = frozenset(
    {
        "cash",
        "current_securities",
        "noncurrent_securities",
        "receivables",
        "inventory",
        "current_assets",
        "noncurrent_assets",
        "ppe",
        "total_assets",
        "payables",
        "current_debt",
        "noncurrent_debt",
        "commercial_paper",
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
    r"debt[- ]to[- ]equity|debt equity|quick ratio|acid[- ]test ratio|"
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


def _add_chain(nodes: list[ExprNode | LeafRef]) -> ExprNode:
    expr: ExprNode | LeafRef = nodes[0]
    for item in nodes[1:]:
        expr = ExprNode(op="add", args=[expr, item])
    assert isinstance(expr, ExprNode)
    return expr


def _period_range(text: str, periods: list[str]) -> list[str]:
    if len(periods) == 2 and re.search(
        r"\b(?:from|between)\s+(?:fy\s*)?(?:19|20)\d\d\s+(?:to|and|through)\s+(?:fy\s*)?(?:19|20)\d\d\b"
        r"|\b(?:fy\s*)?(?:19|20)\d\d\s*[-–]\s*(?:fy\s*)?(?:19|20)\d\d\b",
        text,
    ):
        y0, y1 = sorted(int(p[2:]) for p in periods)
        if 1 <= y1 - y0 <= 5:
            return [f"FY{y}" for y in range(y0, y1 + 1)]
    return periods


def _debt_expr(
    period: str, catalog_metrics: set[str], include_cp: bool
) -> tuple[ExprNode | LeafRef | None, list[str], str | None]:
    has_cur = "current_debt" in catalog_metrics
    has_non = "noncurrent_debt" in catalog_metrics
    has_cp = "commercial_paper" in catalog_metrics
    if not has_cur and not has_non:
        return (
            None,
            [],
            "No separate short-term or long-term debt line items exist in this filing. Total liabilities cannot be substituted for debt.",
        )
    parts: list[str] = []
    if has_cur:
        parts.append("current_debt")
    if has_non:
        parts.append("noncurrent_debt")
    if include_cp:
        if not has_cp:
            return None, [], "Commercial paper is not reported in this filing."
        parts.append("commercial_paper")
    nodes: list[ExprNode | LeafRef] = [
        LeafRef(kind="leaf", metric=m, period=period, statement="balance")
        for m in parts
    ]
    note = (
        "Defined using current and non-current term debt including commercial paper"
        if include_cp and has_cur and has_non
        else (
            "Defined using current and non-current term debt (excluding commercial paper)"
            if has_cp and has_cur and has_non
            else f"Defined using {' and '.join(m.replace('_', ' ') for m in parts)}"
        )
    )
    if len(nodes) == 1:
        return nodes[0], parts, note
    return _add_chain(nodes), parts, note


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
    include_cp = bool(
        re.search(r"\b(?:with|including|plus)\s+commercial paper\b", text)
    )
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
                reason="Do you mean the percentage-point change in margin (margin_1 - margin_0) or relative percentage growth?",
            )
        if len(p_pair) == 2:
            p_hi, p_lo = sorted(p_pair, reverse=True)
            expr = ExprNode(
                op="subtract",
                args=[
                    ExprNode(
                        op="margin",
                        args=[
                            LeafRef(metric=num_metric, period=p_hi, statement="income"),
                            LeafRef(metric="revenue", period=p_hi, statement="income"),
                        ],
                    ),
                    ExprNode(
                        op="margin",
                        args=[
                            LeafRef(metric=num_metric, period=p_lo, statement="income"),
                            LeafRef(metric="revenue", period=p_lo, statement="income"),
                        ],
                    ),
                ],
            )
            return MultiHopPlan(
                family="margin_change",
                metrics=[num_metric, "revenue"],
                periods=[p_hi, p_lo],
                expression=expr,
                definition_note="Percentage-point change computed as later-year margin minus earlier-year margin.",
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
                p_hi, p_lo = sorted(p_pair, reverse=True)
                # Resolution binds sign-aware add vs subtract for CapEx; emit canonical add placeholder for resolver.
                expr = ExprNode(
                    op="subtract",
                    args=[
                        ExprNode(
                            op="add",
                            args=[
                                LeafRef(
                                    metric="operating_cash_flow",
                                    period=p_hi,
                                    statement="cash_flow",
                                    role="ocf",
                                ),
                                LeafRef(
                                    metric="capex",
                                    period=p_hi,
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
                                    period=p_lo,
                                    statement="cash_flow",
                                    role="ocf",
                                ),
                                LeafRef(
                                    metric="capex",
                                    period=p_lo,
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
                    periods=[p_hi, p_lo],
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
    if re.search(r"\bworking capital\b", text):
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
                p_hi, p_lo = sorted(p_pair, reverse=True)
                expr = ExprNode(
                    op="subtract",
                    args=[
                        ExprNode(
                            op="subtract",
                            args=[
                                LeafRef(
                                    metric="current_assets",
                                    period=p_hi,
                                    statement="balance",
                                ),
                                LeafRef(
                                    metric="current_liabilities",
                                    period=p_hi,
                                    statement="balance",
                                ),
                            ],
                        ),
                        ExprNode(
                            op="subtract",
                            args=[
                                LeafRef(
                                    metric="current_assets",
                                    period=p_lo,
                                    statement="balance",
                                ),
                                LeafRef(
                                    metric="current_liabilities",
                                    period=p_lo,
                                    statement="balance",
                                ),
                            ],
                        ),
                    ],
                )
                return MultiHopPlan(
                    family="working_capital_change",
                    metrics=["current_assets", "current_liabilities"],
                    periods=[p_hi, p_lo],
                    expression=expr,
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

    # 4. Net debt (with optional change or ratio)
    if re.search(r"\b(?:net debt|net term debt)\b", text) and len(periods) == 1:
        p = periods[0]
        debt_expr, debt_parts, note = _debt_expr(p, catalog_metrics, include_cp)
        if debt_expr is None:
            return MultiHopPlan(
                family="net_debt",
                metrics=[],
                periods=[p],
                needs_clarification=True,
                reason=note,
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
            cash_desc = "cash and cash equivalents plus current marketable securities"
        else:
            cash_desc = "cash and cash equivalents"
        return MultiHopPlan(
            family="net_debt",
            metrics=debt_parts + cash_parts,
            periods=[p],
            expression=ExprNode(op="subtract", args=[debt_expr, cash_node]),
            definition_note=f"{note}, minus {cash_desc}.",
        )

    # 5. Debt-to-equity ratio
    if re.search(r"\bdebt[- ]to[- ]equity(?:\s+ratio)?\b|\bdebt equity ratio\b", text):
        if "total_liabilities" in metrics and "equity" in metrics:
            return MultiHopPlan(
                family="debt_to_equity",
                metrics=[],
                periods=periods,
                needs_clarification=True,
                reason="Total liabilities cannot be equated with debt for debt-to-equity. Ask using term debt components.",
            )
        if len(periods) == 1:
            p = periods[0]
            debt_expr, debt_parts, note = _debt_expr(p, catalog_metrics, include_cp)
            if debt_expr is None:
                return MultiHopPlan(
                    family="debt_to_equity",
                    metrics=[],
                    periods=[p],
                    needs_clarification=True,
                    reason=note,
                )
            if "equity" not in catalog_metrics:
                return MultiHopPlan(
                    family="debt_to_equity",
                    metrics=debt_parts,
                    periods=[p],
                    needs_clarification=True,
                    reason="Total shareholders' equity is required and unavailable.",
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
                definition_note=f"{note}, divided by total shareholders' equity.",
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
        if re.search(r"\bcurrent assets minus inventor", text) or (
            "current_assets" in metrics and "inventory" in metrics
        ):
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
                definition_note="Defined as (current assets - inventories) / current liabilities.",
            )
        if "cash" not in catalog_metrics or "receivables" not in catalog_metrics:
            return MultiHopPlan(
                family="quick_ratio",
                metrics=[],
                periods=[p],
                needs_clarification=True,
                reason="Quick ratio requires cash and cash equivalents and accounts receivable, which are not both available.",
            )
        num_parts = ["cash"]
        if "current_securities" in catalog_metrics and not exclude_mkt:
            num_parts.append("current_securities")
        num_parts.append("receivables")
        num_expr = _add_chain(
            [LeafRef(metric=m, period=p, statement="balance") for m in num_parts]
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
            definition_note=(
                "Defined as ("
                + " + ".join(m.replace("_", " ") for m in num_parts)
                + ") divided by current liabilities."
            ),
        )

    # 7. Single metric across 3+ periods (or explicit average/sum across 2+ periods)
    expanded_periods = _period_range(text, periods)
    if len(metrics) == 1 and (len(expanded_periods) >= 2):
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
