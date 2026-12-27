"""Typed Decimal evaluation. No source checking or verification logic."""

import re
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Context, Decimal, DecimalException, localcontext

from app.models import Fact

from .parser import Call, Const

CONST_VALUES: dict[tuple[str, str], tuple[Decimal, str, str]] = {
    ("1", "scalar"): (Decimal(1), "number", "scalar"),
    ("360", "days"): (Decimal(360), "number", "days"),
    ("365", "days"): (Decimal(365), "number", "days"),
}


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
    with localcontext(Context(prec=34, rounding=ROUND_HALF_EVEN)):
        scaled_value = f.value * f.scale
    return Result(scaled_value, kind, unit)


def apply(node: Call, args: list[Result], facts: dict[str, Fact]) -> Result | Failure:
    a, b = args[:2]
    x, y = a.value, b.value
    op = node.op
    mismatch = Failure("unit_mismatch", "The operation does not accept these units.")
    if op == "multiply":
        if {a.unit, b.unit} == {"days", "ratio"}:
            return Result(x * y, "number", "days")
        if a.result_type == "ratio" or b.result_type == "ratio":
            target = b if a.result_type == "ratio" else a
            if target.unit == "scalar":
                return mismatch
            return Result(x * y, target.result_type, target.unit)
        if b.unit == "count" and a.unit.endswith("/share"):
            return Result(x * y, "currency", a.unit.removesuffix("/share"))
        if a.unit == "count" and b.unit.endswith("/share"):
            return Result(x * y, "currency", b.unit.removesuffix("/share"))
        return mismatch
    if op == "subtract" and a.unit == "scalar" and b.result_type == "ratio":
        return Result(x - y, "ratio", "ratio")
    if any(v.unit != a.unit or v.result_type != a.result_type for v in args):
        return mismatch
    if a.unit == "scalar":
        return mismatch
    if op in ("margin", "ratio") and (a.result_type != "currency" or "/" in a.unit):
        return mismatch
    if op in ("divide", "percent_change", "cagr") and a.unit == "days":
        return mismatch
    if op in ("add", "subtract", "average"):
        total = sum((v.value for v in args), Decimal(0))
        unit = a.unit
        if op == "subtract":
            total = x - y
            if a.result_type == "percent":
                unit = "pp"
        elif op == "average":
            total /= len(args)
        return Result(total, a.result_type, unit)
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


@dataclass(frozen=True)
class EvalStep:
    step_id: str
    op: str
    inputs: tuple[str, ...]
    fact_ids: tuple[str, ...]
    depends_on: tuple[str, ...]
    result: Result


def const_operand(node: Const) -> Result | Failure:
    spec = CONST_VALUES.get((node.value, node.unit))
    if spec is None:
        return Failure("invalid_constant", "Unsupported constant.")
    value, result_type, unit = spec
    return Result(value, result_type, unit)


def evaluate(tree: Call, facts: dict[str, Fact]) -> Result | Failure:
    def visit(node):
        if isinstance(node, Const):
            return const_operand(node)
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


def evaluate_steps(tree: Call, facts: dict[str, Fact]) -> list[EvalStep] | Failure:
    """Return ordered bottom-up intermediate + root evaluation steps."""
    steps: list[EvalStep] = []

    def walk(node: Call | Const | str) -> tuple[Result, str, tuple[str, ...]] | Failure:
        if isinstance(node, Const):
            val = const_operand(node)
            if isinstance(val, Failure):
                return val
            return val, node.token, ()
        if isinstance(node, str):
            if node not in facts:
                return Failure("unknown_fact", "A requested fact is unavailable.")
            val = operand(facts[node])
            if isinstance(val, Failure):
                return val
            return val, node, (node,)
        child_results: list[Result] = []
        child_inputs: list[str] = []
        leaf_ids: list[str] = []
        deps: list[str] = []
        for arg in node.args:
            out = walk(arg)
            if isinstance(out, Failure):
                return out
            res, ref, arg_leaves = out
            child_results.append(res)
            child_inputs.append(ref)
            if isinstance(arg, Call):
                deps.append(ref)
            for k in arg_leaves:
                if k not in leaf_ids:
                    leaf_ids.append(k)
        node_res = apply(node, child_results, facts)
        if isinstance(node_res, Failure):
            return node_res
        step_id = f"s{len(steps) + 1}"
        steps.append(
            EvalStep(
                step_id=step_id,
                op=node.op,
                inputs=tuple(child_inputs),
                fact_ids=tuple(leaf_ids),
                depends_on=tuple(deps),
                result=node_res,
            )
        )
        return node_res, step_id, tuple(leaf_ids)

    try:
        with localcontext(Context(prec=34, rounding=ROUND_HALF_EVEN)):
            out = walk(tree)
            if isinstance(out, Failure):
                return out
            return steps
    except DecimalException:
        return Failure(
            "decimal_error", "The result is outside the supported numeric range."
        )
