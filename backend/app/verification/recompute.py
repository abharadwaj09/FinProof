"""Independent, bottom-up arithmetic over the parser's call tree."""

from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Context, Decimal, DecimalException, localcontext

from app.calculation_engine.parser import Call, Const
from app.models import Fact

from .temporal import is_exact_roa_margin

# Independent constant table (do not import evaluator's mapping).
_CONST_SPECS: dict[tuple[str, str], tuple[Decimal, tuple[str, str | None]]] = {
    ("1", "scalar"): (Decimal(1), ("scalar", None)),
    ("360", "days"): (Decimal(360), ("days", None)),
    ("365", "days"): (Decimal(365), ("days", None)),
}


@dataclass(frozen=True)
class RecomputedStep:
    step_id: str
    op: str
    inputs: tuple[str, ...]
    fact_ids: tuple[str, ...]
    depends_on: tuple[str, ...]
    value: Decimal
    dimension: tuple[str, str | None]


def _step_dimension(
    op: str, children: list[tuple[str, str | None]]
) -> tuple[str, str | None]:
    a, b = children[:2]
    if op == "multiply":
        if {a[0], b[0]} == {"days", "ratio"}:
            return ("days", None)
        if a[0] == "ratio" and b[0] != "scalar":
            return b
        if b[0] == "ratio" and a[0] != "scalar":
            return a
        if {a[0], b[0]} == {"per_share", "count"}:
            return ("monetary", a[1] if a[0] == "per_share" else b[1])
        raise ValueError("Incompatible multiply dimensions")
    if op == "subtract" and a[0] == "scalar" and b[0] == "ratio":
        return ("ratio", None)
    if len(set(children)) != 1:
        raise ValueError("Incompatible operand dimensions")
    if a[0] == "scalar":
        raise ValueError("Scalar constant cannot be used with this operation")
    if op == "subtract" and a[0] in {"percent", "percentage_points"}:
        return ("percentage_points", None)
    if op in {"divide", "ratio"}:
        if a[0] == "days":
            raise ValueError("Days cannot be divided directly")
        if op == "ratio" and a[0] != "monetary":
            raise ValueError("Ratio requires monetary operands")
        return ("ratio", None)
    if op in {"percent_change", "margin", "cagr"}:
        if a[0] == "days":
            raise ValueError("Days cannot be used in percentage operations")
        if op == "margin" and a[0] != "monetary":
            raise ValueError("Margin requires monetary operands")
        return ("percent", None)
    return a


def recompute_steps(
    tree: Call, facts: dict[str, Fact]
) -> tuple[Decimal | None, list[RecomputedStep], list[str]]:
    warnings: list[str] = []
    steps: list[RecomputedStep] = []

    def walk(expr) -> tuple[Decimal, str, tuple[str, ...], tuple[str, str | None]]:
        if isinstance(expr, Const):
            spec = _CONST_SPECS.get((expr.value, expr.unit))
            if spec is None:
                raise ValueError("Unsupported constant")
            val, dim = spec
            return val, f"const({expr.value},{expr.unit})", (), dim
        if isinstance(expr, str):
            source = facts[expr]
            return (
                Decimal(source.scale) * source.value,
                expr,
                (expr,),
                (
                    getattr(source, "fact_type", "monetary"),
                    getattr(source, "currency", None),
                ),
            )
        child_outputs = [walk(child) for child in expr.args]
        values = [out[0] for out in child_outputs]
        child_refs = tuple(out[1] for out in child_outputs)
        depends_on = tuple(
            out[1]
            for child, out in zip(expr.args, child_outputs, strict=True)
            if isinstance(child, Call)
        )
        leaf_ids: list[str] = []
        for out in child_outputs:
            for fid in out[2]:
                if fid not in leaf_ids:
                    leaf_ids.append(fid)
        dim = _step_dimension(expr.op, [out[3] for out in child_outputs])
        left, right = values[:2]
        match expr.op:
            case "add":
                number = left + right
            case "subtract":
                number = left - right
            case "average":
                number = sum(values) / Decimal(len(values))
            case "multiply":
                number = left * right
            case "divide" | "ratio":
                number = left / right
            case "margin":
                number = (left / right) * Decimal(100)
                if not is_exact_roa_margin(expr, facts) and (
                    number < 0 or number > 100
                ):
                    warnings.append("Margin outside 0–100%.")
            case "percent_change":
                number = ((left - right) / right) * Decimal(100)
                if number > 1000:
                    warnings.append("Growth exceeds 1000%.")
            case "cagr":
                first = facts[expr.args[0]].period_end_date
                last = facts[expr.args[1]].period_end_date
                if (
                    not first
                    or not last
                    or first.year >= last.year
                    or left <= 0
                    or right <= 0
                ):
                    raise ValueError("Invalid growth endpoints")
                power = Decimal(1) / Decimal(last.year - first.year)
                number = ((right / left) ** power - Decimal(1)) * Decimal(100)
                if number > 1000:
                    warnings.append("Growth exceeds 1000%.")
            case _:
                raise ValueError("Unsupported expression")
        step_id = f"s{len(steps) + 1}"
        steps.append(
            RecomputedStep(
                step_id=step_id,
                op=expr.op,
                inputs=child_refs,
                fact_ids=tuple(leaf_ids),
                depends_on=depends_on,
                value=number,
                dimension=dim,
            )
        )
        return number, step_id, tuple(leaf_ids), dim

    with localcontext(Context(prec=34, rounding=ROUND_HALF_EVEN)):
        try:
            final_val, _, _, _ = walk(tree)
            return final_val, steps, warnings
        except (DecimalException, ValueError):
            return None, [], warnings


def recompute(tree: Call, facts: dict[str, Fact]):
    value, _, warnings = recompute_steps(tree, facts)
    return value, warnings
