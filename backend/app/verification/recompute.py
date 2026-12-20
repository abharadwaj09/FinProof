"""Independent, bottom-up arithmetic over the parser's call tree."""

from decimal import ROUND_HALF_EVEN, Context, Decimal, DecimalException, localcontext

from app.calculation_engine.parser import Call
from app.models import Fact


def recompute(tree: Call, facts: dict[str, Fact]):
    warnings = []

    def walk(expr):
        if isinstance(expr, str):
            source = facts[expr]
            return Decimal(source.scale) * source.value
        values = [walk(child) for child in expr.args]
        left, right = values[:2]
        match expr.op:
            case "add":
                return left + right
            case "subtract":
                return left - right
            case "average":
                return sum(values) / Decimal(len(values))
            case "multiply":
                return left * right
            case "divide" | "ratio":
                return left / right
            case "margin":
                number = (left / right) * Decimal(100)
                if number < 0 or number > 100:
                    warnings.append("Margin outside 0–100%.")
                return number
            case "percent_change":
                number = ((left - right) / right) * Decimal(100)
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
            case _:
                raise ValueError("Unsupported expression")
        if number > 1000:
            warnings.append("Growth exceeds 1000%.")
        return number

    with localcontext(Context(prec=34, rounding=ROUND_HALF_EVEN)):
        try:
            return walk(tree), warnings
        except (DecimalException, ValueError):
            return None, warnings
