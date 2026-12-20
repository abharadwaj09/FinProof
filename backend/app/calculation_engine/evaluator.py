"""Typed Decimal evaluation. No source checking or verification logic."""

import re
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Context, Decimal, DecimalException, localcontext

from app.models import Fact

from .parser import Call


@dataclass(frozen=True)
class Result:
    value: Decimal
    result_type: str
    unit: str


@dataclass(frozen=True)
class Failure:
    code: str
    message: str


def operand(f: Fact) -> Result | Failure:
    if f.scale <= 0 or not f.value.is_finite():
        return Failure("invalid_operand", "Expected a positive scale and finite value.")
    if f.fact_type in ("monetary", "per_share") and not f.currency:
        return Failure("missing_currency", "Currency is required.")
    kind, unit = {
        "monetary": ("currency", f.currency),
        "per_share": ("currency", f"{f.currency}/share"),
        "count": ("number", "count"),
        "ratio": ("ratio", "ratio"),
        "percent": ("percent", "%"),
    }[f.fact_type]
    return Result(f.value * f.scale, kind, unit)


def apply(node: Call, args: list[Result], facts: dict[str, Fact]) -> Result | Failure:
    a, b = args[:2]
    x, y = a.value, b.value
    op = node.op
    mismatch = Failure("unit_mismatch", "The operation does not accept these units.")
    if op == "multiply":
        if a.result_type == "ratio" or b.result_type == "ratio":
            target = b if a.result_type == "ratio" else a
            return Result(x * y, target.result_type, target.unit)
        if b.unit == "count" and a.unit.endswith("/share"):
            return Result(x * y, "currency", a.unit.removesuffix("/share"))
        if a.unit == "count" and b.unit.endswith("/share"):
            return Result(x * y, "currency", b.unit.removesuffix("/share"))
        return mismatch
    if any(v.unit != a.unit or v.result_type != a.result_type for v in args):
        return mismatch
    if op in ("margin", "ratio") and (a.result_type != "currency" or "/" in a.unit):
        return mismatch
    if op in ("add", "subtract", "average"):
        total = sum((v.value for v in args), Decimal(0))
        if op == "subtract":
            total = x - y
        elif op == "average":
            total /= len(args)
        return Result(total, a.result_type, a.unit)
    if op == "cagr":
        start, end = (facts[k].period_end_date for k in node.args)
        annual = all(re.fullmatch(r"FY[0-9]{4}", facts[k].period) for k in node.args)
        if (
            not annual
            or not start
            or not end
            or end.year <= start.year
            or min(x, y) <= 0
        ):
            return Failure(
                "invalid_cagr", "Use positive values and earlier year-end first."
            )
        years = end.year - start.year
        return Result(((y / x) ** (Decimal(1) / years) - 1) * 100, "percent", "%")
    if y == 0:
        return Failure("division_by_zero", "The denominator is zero.")
    if op == "percent_change":
        return Result((x - y) / y * 100, "percent", "%")
    if op == "margin":
        return Result(x / y * 100, "percent", "%")
    return Result(x / y, "ratio", "ratio")


def evaluate(tree: Call, facts: dict[str, Fact]) -> Result | Failure:
    def visit(node):
        if isinstance(node, str):
            if node not in facts:
                return Failure("unknown_fact", "A requested fact is unavailable.")
            return operand(facts[node])
        values = []
        for arg in node.args:
            value = visit(arg)
            if isinstance(value, Failure):
                return value
            values.append(value)
        return apply(node, values, facts)

    try:
        with localcontext(Context(prec=34, rounding=ROUND_HALF_EVEN)):
            return visit(tree)
    except DecimalException:
        return Failure(
            "decimal_error", "The result is outside the supported numeric range."
        )
