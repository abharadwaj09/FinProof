"""Independent fiscal alignment for stock/flow ratios and day-count expressions.

No company-specific metrics or values are required. Accept only supported
annual shapes with explicit fiscal labels and dates; unsupported alignments
must not become verified merely because the arithmetic recomputes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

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


def annual_stock_flow(node: Call, facts: dict[str, Fact]) -> StockFlowAlignment:
    """Identify a direct annual flow and an average of opening/closing stocks."""
    if node.op not in {"ratio", "divide"} or len(node.args) != 2:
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
