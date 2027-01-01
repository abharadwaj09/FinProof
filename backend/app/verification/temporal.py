"""Independent fiscal alignment for stock/flow ratios and day-count expressions.

No company-specific metrics or values are required. Accept only supported
annual shapes with explicit fiscal labels and dates; unsupported alignments
must not become verified merely because the arithmetic recomputes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Context, DecimalException, localcontext

from app.calculation_engine.parser import Call, Const
from app.models import Fact

_FY = re.compile(r"FY([0-9]{4})")
_ANNUAL_LENGTHS = {364, 365, 366, 371}
_FLOW_STATEMENTS = {"income", "cash_flow"}


@dataclass(frozen=True)
class FiscalAnchor:
    period: str
    end: date
    opening: date | None


@dataclass(frozen=True)
class StockFlowAlignment:
    applicable: bool
    anchor: FiscalAnchor | None = None


@dataclass(frozen=True)
class DayAnchor:
    fiscal: FiscalAnchor
    basis: str


def _year(fact: Fact) -> int | None:
    match = _FY.fullmatch(fact.period or "")
    return int(match.group(1)) if match else None


def annual_operating_cash_flow_ratio(
    node: Call, facts: dict[str, Fact]
) -> StockFlowAlignment:
    """Require annual flow and closing liability facts from the same filing."""
    if node.op not in {"ratio", "divide", "margin"} or len(node.args) != 2:
        return StockFlowAlignment(False)
    if not all(isinstance(arg, str) for arg in node.args):
        return StockFlowAlignment(False)
    a, b = (facts[key] for key in node.args)
    if {a.metric_normalized, b.metric_normalized} != {
        "operating_cash_flow",
        "current_liabilities",
    }:
        return StockFlowAlignment(False)
    flow, stock = (a, b) if a.metric_normalized == "operating_cash_flow" else (b, a)
    invalid = StockFlowAlignment(True)
    if (
        flow.document_id != stock.document_id
        or flow.statement != "cash_flow"
        or flow.period_type != "duration"
        or stock.statement != "balance"
        or stock.period_type != "instant"
        or _year(flow) is None
        or flow.period != stock.period
        or flow.period_end_date is None
        or flow.period_end_date != stock.period_end_date
        or any(
            f.fact_type != "monetary" or not f.value.is_finite() or f.scale <= 0
            for f in (flow, stock)
        )
        or stock.value <= 0
        or stock.period_start_date is not None
        or (
            flow.period_start_date is not None
            and (flow.period_end_date - flow.period_start_date).days + 1
            not in _ANNUAL_LENGTHS
        )
    ):
        return invalid
    return StockFlowAlignment(
        True, FiscalAnchor(flow.period, flow.period_end_date, None)
    )


_DASH_PLACEHOLDERS = frozenset({"-", "–", "—", "−"})


def is_exact_roa_margin(node: Call, facts: dict[str, Fact]) -> bool:
    """Return True strictly for margin(net_income(income), average(total_assets(balance), total_assets(balance)))."""
    if node.op != "margin" or len(node.args) != 2:
        return False
    left_arg, right_arg = node.args
    if not (
        isinstance(left_arg, str)
        and isinstance(right_arg, Call)
        and right_arg.op == "average"
        and len(right_arg.args) == 2
        and all(isinstance(arg, str) for arg in right_arg.args)
    ):
        return False
    if left_arg not in facts or any(k not in facts for k in right_arg.args):
        return False
    flow = facts[left_arg]
    stocks = [facts[k] for k in right_arg.args]
    return (
        flow.metric_normalized == "net_income"
        and flow.statement == "income"
        and all(
            s.metric_normalized == "total_assets" and s.statement == "balance"
            for s in stocks
        )
    )


def _direct_annual_stock_flow(node: Call, facts: dict[str, Fact]) -> StockFlowAlignment:
    """Identify a direct annual flow and an average of opening/closing stocks."""
    exact_roa = is_exact_roa_margin(node, facts)
    if node.op not in {"ratio", "divide"} and not exact_roa:
        return StockFlowAlignment(False)
    a, b = node.args
    if isinstance(a, str):
        a, b = b, a
    if not (isinstance(a, Call) and a.op == "average" and isinstance(b, str)):
        return StockFlowAlignment(False)
    flow = facts[b]
    if flow.statement not in _FLOW_STATEMENTS and flow.period_type != "duration":
        return StockFlowAlignment(False)
    stocks = [facts[key] for key in a.references()]
    if not any(f.statement == "balance" or f.period_type == "instant" for f in stocks):
        return StockFlowAlignment(False)
    invalid = StockFlowAlignment(True)
    if len(a.args) != 2 or not all(isinstance(arg, str) for arg in a.args):
        return invalid
    if (
        len(stocks) != 2
        or len({f.fact_id for f in stocks}) != 2
        or not stocks[0].metric_normalized
        or stocks[0].metric_normalized != stocks[1].metric_normalized
        or stocks[0].section != stocks[1].section
        or any(
            f.statement != "balance"
            or f.period_type != "instant"
            or f.fact_type != "monetary"
            or f.period_end_date is None
            for f in stocks
        )
        or flow.statement not in _FLOW_STATEMENTS
        or flow.period_type != "duration"
        or flow.fact_type != "monetary"
        or flow.period_end_date is None
    ):
        return invalid
    # Formula-scoped non-negative endpoint and strictly positive average check
    # for inventory turnover and return on assets (no ambiguous dash zeros).
    is_inv_turnover = (
        node.op == "ratio"
        and flow.metric_normalized == "cost_of_revenue"
        and flow.statement == "income"
        and all(
            s.metric_normalized == "inventory" and s.statement == "balance"
            for s in stocks
        )
    )
    if exact_roa or is_inv_turnover:
        if any(
            not f.value.is_finite()
            or f.scale <= 0
            or f.value < 0
            or (getattr(f, "raw_text", "") or "").strip() in _DASH_PLACEHOLDERS
            for f in stocks
        ):
            return invalid
        if (
            stocks[0].value * stocks[0].scale + stocks[1].value * stocks[1].scale
            <= 0
        ):
            return invalid
    # Each endpoint is independently backed by a real cell and fiscal date.
    opening, closing = sorted(stocks, key=lambda f: f.period_end_date)
    start, end = opening.period_end_date, closing.period_end_date
    assert start is not None and end is not None
    prior_year, current_year = _year(opening), _year(closing)
    if (
        prior_year is None
        or current_year != prior_year + 1
        or closing.period != flow.period
        or flow.period_end_date != end
        or (end - start).days not in _ANNUAL_LENGTHS
        or (
            flow.period_start_date is not None
            and flow.period_start_date != start + timedelta(days=1)
        )
    ):
        return invalid
    return StockFlowAlignment(True, FiscalAnchor(closing.period, end, start))


def annual_purchases(node: Call, facts: dict[str, Fact]) -> StockFlowAlignment:
    """Prove COGS + (closing inventory - opening inventory) for one FY.

    Purchases here is a derived estimate, not an independently reported line.
    Limit the special temporal/scope exception to this exact documented shape.
    """
    if node.op != "add" or len(node.args) != 2:
        return StockFlowAlignment(False)
    flow, delta = node.args
    if isinstance(delta, str):
        flow, delta = delta, flow
    if not (
        isinstance(flow, str)
        and isinstance(delta, Call)
        and delta.op == "subtract"
        and len(delta.args) == 2
        and all(isinstance(arg, str) for arg in delta.args)
    ):
        return StockFlowAlignment(False)
    closing, opening = delta.args
    assert isinstance(closing, str) and isinstance(opening, str)
    cost = facts[flow]
    first, last = facts[opening], facts[closing]
    if (
        cost.metric_normalized != "cost_of_revenue"
        or first.metric_normalized != "inventory"
        or last.metric_normalized != "inventory"
    ):
        return StockFlowAlignment(False)
    invalid = StockFlowAlignment(True)
    if (
        cost.statement != "income"
        or first.period_end_date is None
        or last.period_end_date is None
        or first.period_end_date >= last.period_end_date
        or any(
            f.scale <= 0 or not f.value.is_finite() or f.value < 0
            for f in (cost, first, last)
        )
        or cost.value == 0
    ):
        return invalid
    aligned = _direct_annual_stock_flow(
        Call("ratio", (Call("average", (opening, closing)), flow)), facts
    )
    if aligned.anchor is None:
        return invalid
    try:
        with localcontext(Context(prec=34, rounding=ROUND_HALF_EVEN)):
            purchases = cost.value * cost.scale + (
                last.value * last.scale - first.value * first.scale
            )
    except DecimalException:
        return invalid
    if not purchases.is_finite() or purchases <= 0:
        return invalid
    return StockFlowAlignment(True, aligned.anchor)


def annual_stock_flow(node: Call, facts: dict[str, Fact]) -> StockFlowAlignment:
    """Align an annual flow (direct or bounded purchases) with stock endpoints."""
    direct = _direct_annual_stock_flow(node, facts)
    if direct.applicable or node.op not in {"ratio", "divide"}:
        return direct
    a, b = node.args
    if isinstance(b, Call) and b.op == "average":
        a, b = b, a
    if not (isinstance(a, Call) and a.op == "average" and isinstance(b, Call)):
        return direct
    purchases = annual_purchases(b, facts)
    if not purchases.applicable:
        return direct
    invalid = StockFlowAlignment(True)
    if purchases.anchor is None:
        return invalid
    if len(a.args) != 2 or not all(isinstance(arg, str) for arg in a.args):
        return invalid
    if any(facts[key].metric_normalized != "payables" for key in a.references()):
        return invalid
    flow = next(arg for arg in b.args if isinstance(arg, str))
    aligned = _direct_annual_stock_flow(Call("ratio", (a, flow)), facts)
    return StockFlowAlignment(
        True, purchases.anchor if aligned.anchor == purchases.anchor else None
    )


def _single_year_anchor(rows: list[Fact]) -> FiscalAnchor | None:
    if not rows or any(_year(f) is None or f.period_end_date is None for f in rows):
        return None
    if len({(f.period, f.period_end_date) for f in rows}) != 1:
        return None
    end = rows[0].period_end_date
    assert end is not None
    openings = {
        f.period_start_date - timedelta(days=1)
        for f in rows
        if f.period_type == "duration" and f.period_start_date is not None
    }
    if len(openings) > 1:
        return None
    opening = next(iter(openings), None)
    if opening is not None and (end - opening).days not in _ANNUAL_LENGTHS:
        return None
    return FiscalAnchor(rows[0].period, end, opening)


def _day_anchor(node: Call | Const | str, facts: dict[str, Fact]) -> DayAnchor | None:
    if not isinstance(node, Call):
        return None
    if node.op in {"add", "subtract", "average"}:
        return combined_day_anchor(node, facts)
    if node.op != "multiply" or len(node.args) != 2:
        return None
    a, b = node.args
    if isinstance(b, Const):
        a, b = b, a
    if not (
        isinstance(a, Const)
        and a.unit == "days"
        and a.value in {"360", "365"}
        and isinstance(b, Call)
    ):
        return None
    aligned = annual_stock_flow(b, facts)
    fiscal = (
        aligned.anchor
        if aligned.applicable
        else _single_year_anchor([facts[key] for key in b.references()])
    )
    return DayAnchor(fiscal, a.value) if fiscal is not None else None


def combined_day_anchor(node: Call, facts: dict[str, Fact]) -> DayAnchor | None:
    """Day components must refer to the same annual interval and convention."""
    if node.op not in {"add", "subtract", "average"}:
        return None
    anchors = [_day_anchor(child, facts) for child in node.args]
    if not anchors or any(anchor is None for anchor in anchors):
        return None
    valid = [anchor for anchor in anchors if anchor is not None]
    if len({(a.fiscal.period, a.fiscal.end, a.basis) for a in valid}) != 1:
        return None
    openings = {a.fiscal.opening for a in valid if a.fiscal.opening is not None}
    if len(openings) > 1:
        return None
    first = valid[0]
    return DayAnchor(
        FiscalAnchor(first.fiscal.period, first.fiscal.end, next(iter(openings), None)),
        first.basis,
    )
