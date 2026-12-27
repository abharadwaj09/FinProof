"""Generate and execute the exact Decimal Python replay shown to users.

The source is generated only from the already parsed calculation tree and
verified fact objects. It is not model-authored or user-authored Python.
"""

from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from decimal import Decimal, DecimalException

from app.calculation_engine.parser import Call, Const

_TIMEOUT_SECONDS = 2.0
_MAX_CODE_CHARS = 16_384
_MAX_OUTPUT_CHARS = 256
_SAFE_SCALE_MAX = 9_223_372_036_854_775_807
_VARIABLES = tuple("abcdefghijklmnopqrstuvwxyz") + tuple(
    f"f_{index}" for index in range(1, 23)
)
_DECIMAL_IMPORTS = ("Context", "Decimal", "ROUND_HALF_EVEN", "localcontext")
_DECIMAL_NAMES = frozenset(_DECIMAL_IMPORTS)

_RUNNER = r"""
import decimal

source_lines = []
while True:
    try:
        source_lines.append(input())
    except EOFError:
        break
source = "\n".join(source_lines)

def _decimal_import(name, globals=None, locals=None, fromlist=(), level=0):
    if name != "decimal" or level != 0:
        raise ImportError("Only the decimal module is available.")
    return decimal

namespace = {
    "__builtins__": {
        "__import__": _decimal_import,
        "print": print,
    }
}
exec(compile(source, "<finproof-calculation>", "exec"), namespace, namespace)
"""


@dataclass(frozen=True)
class PythonExecution:
    output: str | None
    value: Decimal | None
    error: str | None = None


def _safe_fact_comment(fact, document_number: int | None = None) -> str:
    metric = getattr(fact, "metric_normalized", None)
    if not isinstance(metric, str) or not re.fullmatch(r"[a-z0-9_]{1,80}", metric):
        metric = "financial_fact"
    period = getattr(fact, "period", None)
    if not isinstance(period, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,20}", period):
        period = "period"
    page = getattr(fact, "printed_page_number", None)
    if type(page) is not int or page < 1:
        index = getattr(fact, "pdf_page_index", None)
        page = index + 1 if type(index) is int and index >= 0 else None
    source = (
        "footnote"
        if str(getattr(fact, "fact_id", "")).startswith("d_")
        or getattr(fact, "source_kind", None) == "footnote"
        else "statement"
    )
    parts = [f"doc_{document_number}"] if document_number is not None else []
    if source == "footnote":
        parts.append(source)
        note = getattr(fact, "note_number", None)
        if isinstance(note, str) and re.fullmatch(r"[A-Za-z0-9.]{1,12}", note):
            parts.append(f"Note {note}")
        parts.extend([metric, period])
    else:
        parts.extend([metric, period, source])
    if page is not None:
        parts.append(f"page_{page}")
    return "  # " + " ".join(parts)


def _fact_assignment(name: str, fact, document_number: int | None = None) -> str:
    value = getattr(fact, "value", None)
    scale = getattr(fact, "scale", None)
    if not isinstance(value, Decimal) or not value.is_finite():
        raise ValueError("A finite Decimal source value is required.")
    if type(scale) is not int or not 1 <= scale <= _SAFE_SCALE_MAX:
        raise ValueError("A positive bounded integer source scale is required.")
    comment = _safe_fact_comment(fact, document_number)
    return f'    {name} = Decimal("{value}") * {scale}{comment}'


def _base_lines(facts: list[tuple[str, object]]) -> list[str]:
    lines = [
        "from decimal import Context, Decimal, ROUND_HALF_EVEN, localcontext",
        "",
        "with localcontext(Context(prec=34, rounding=ROUND_HALF_EVEN)):",
    ]
    document_numbers: dict[str, int] = {}
    for _, fact in facts:
        document_id = getattr(fact, "document_id", None)
        if isinstance(document_id, str) and document_id not in document_numbers:
            document_numbers[document_id] = len(document_numbers) + 1
    multi_document = len(document_numbers) > 1
    for name, fact in facts:
        number = (
            document_numbers.get(getattr(fact, "document_id", None))
            if multi_document
            else None
        )
        lines.append(_fact_assignment(name, fact, number))
    return lines


def _unit_comment(unit: str | None) -> str:
    if unit == "pp":
        return "percentage points"
    if unit == "%":
        return "percent"
    if isinstance(unit, str) and re.fullmatch(r"[A-Za-z0-9/_-]{1,32}", unit):
        return unit
    return "number"


def generate_lookup_python(fact, result_unit: str | None = None) -> str:
    """Create a standalone replay for a directly cited source fact."""
    lines = _base_lines([("a", fact)])
    lines.extend(
        [
            "    result = a",
            f"    # Output unit: {_unit_comment(result_unit)}",
            "    print(result)",
        ]
    )
    code = "\n".join(lines)
    _validate_python(code)
    return code


def generate_calculation_python(
    tree: Call, facts: dict[str, object], result_unit: str | None = None
) -> str:
    """Compile the parsed calculation tree into deterministic Python."""
    references = list(dict.fromkeys(tree.references()))
    if not references or len(references) > len(_VARIABLES):
        raise ValueError("The calculation has an unsupported evidence-reference count.")
    missing = [key for key in references if key not in facts]
    if missing:
        raise ValueError("The calculation references unavailable financial facts.")

    variable_by_fact = {
        fact_id: _VARIABLES[index] for index, fact_id in enumerate(references)
    }
    fact_lines = [(variable_by_fact[fact_id], facts[fact_id]) for fact_id in references]
    lines = _base_lines(fact_lines)
    cagr_count = 0
    step_count = 0

    def emit(node: Call | Const | str, inline: bool) -> str:
        nonlocal cagr_count, step_count
        if isinstance(node, Const):
            return f'Decimal("{node.value}")'
        if isinstance(node, str):
            try:
                return variable_by_fact[node]
            except KeyError as exc:
                raise ValueError(
                    "A calculation leaf is not bound to a source fact."
                ) from exc
        arguments = [emit(child, False) for child in node.args]
        if node.op == "add":
            expression = f"{arguments[0]} + {arguments[1]}"
        elif node.op == "subtract":
            expression = f"{arguments[0]} - {arguments[1]}"
        elif node.op == "multiply":
            expression = f"{arguments[0]} * {arguments[1]}"
        elif node.op in {"divide", "ratio"}:
            expression = f"{arguments[0]} / {arguments[1]}"
        elif node.op == "margin":
            expression = f"{arguments[0]} / {arguments[1]} * 100"
        elif node.op == "percent_change":
            expression = f"({arguments[0]} - {arguments[1]}) / {arguments[1]} * 100"
        elif node.op == "average":
            expression = f"({' + '.join(arguments)}) / Decimal({len(arguments)})"
        elif node.op == "cagr":
            first_id, last_id = node.args
            if not isinstance(first_id, str) or not isinstance(last_id, str):
                raise ValueError("CAGR requires direct fact references.")
            first_date = getattr(facts[first_id], "period_end_date", None)
            last_date = getattr(facts[last_id], "period_end_date", None)
            if first_date is None or last_date is None:
                raise ValueError("CAGR requires verified fiscal period end dates.")
            years = last_date.year - first_date.year
            if years <= 0:
                raise ValueError("CAGR requires an earlier start period.")
            if not (
                re.fullmatch(
                    r"FY[0-9]{4}",
                    str(getattr(facts[first_id], "period", "")),
                )
                and re.fullmatch(
                    r"FY[0-9]{4}",
                    str(getattr(facts[last_id], "period", "")),
                )
            ):
                raise ValueError("CAGR requires annual fiscal-year facts.")
            cagr_count += 1
            years_name = f"years_{cagr_count}"
            lines.append(f"    {years_name} = {years}  # elapsed fiscal year-end years")
            expression = (
                f"(({arguments[1]} / {arguments[0]}) "
                f"** (Decimal(1) / {years_name}) - 1) * 100"
            )
        else:
            raise ValueError("Unsupported calculation operation.")
        if inline:
            return expression
        step_count += 1
        name = f"step_{step_count}"
        lines.append(f"    {name} = {expression}")
        return name

    expression = emit(tree, True)
    lines.extend(
        [
            f"    result = {expression}",
            f"    # Output unit: {_unit_comment(result_unit)}",
            "    print(result)",
        ]
    )
    code = "\n".join(lines)
    _validate_python(code)
    return code


def _is_name(node: ast.AST, name: str) -> bool:
    return isinstance(node, ast.Name) and node.id == name


def _validate_expression(node: ast.AST, available: set[str]) -> None:
    if isinstance(node, ast.Name):
        if not isinstance(node.ctx, ast.Load) or node.id not in available:
            raise ValueError("Python replay references an unavailable name.")
        return
    if isinstance(node, ast.Constant):
        if type(node.value) is not int or abs(node.value) > _SAFE_SCALE_MAX:
            raise ValueError("Only bounded integer arithmetic literals are permitted.")
        return
    if isinstance(node, ast.BinOp):
        if not isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)):
            raise TypeError("Unsupported Python arithmetic operator.")
        if isinstance(node.op, ast.Pow):
            exponent = node.right
            if not (
                isinstance(exponent, ast.BinOp)
                and isinstance(exponent.op, ast.Div)
                and isinstance(exponent.left, ast.Call)
                and _is_name(exponent.left.func, "Decimal")
                and len(exponent.left.args) == 1
                and isinstance(exponent.left.args[0], ast.Constant)
                and exponent.left.args[0].value == 1
                and not exponent.left.keywords
                and isinstance(exponent.right, ast.Name)
                and re.fullmatch(r"years_[0-9]+", exponent.right.id)
            ):
                raise ValueError(
                    "Exponentiation is restricted to the generated CAGR form."
                )
        _validate_expression(node.left, available)
        _validate_expression(node.right, available)
        return
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        _validate_expression(node.operand, available)
        return
    if isinstance(node, ast.Call) and _is_name(node.func, "Decimal"):
        if (
            len(node.args) != 1
            or node.keywords
            or not isinstance(node.args[0], ast.Constant)
            or type(node.args[0].value) not in (str, int)
        ):
            raise ValueError("Decimal may only receive a literal value.")
        literal = node.args[0].value
        if isinstance(literal, str):
            if len(literal) > 128:
                raise ValueError("Decimal literal exceeds its size limit.")
            try:
                parsed = Decimal(literal)
            except Exception as exc:
                raise ValueError("Decimal literal is invalid.") from exc
            if not parsed.is_finite() or abs(parsed.adjusted()) > 1000:
                raise ValueError("Decimal literal exceeds its exponent limit.")
        elif abs(literal) > _SAFE_SCALE_MAX:
            raise ValueError("Decimal integer literal exceeds its size limit.")
        return
    raise ValueError("Python replay contains a forbidden expression.")


def _validate_python(code: str) -> None:
    if not isinstance(code, str) or not code or len(code) > _MAX_CODE_CHARS:
        raise ValueError("Python replay source is empty or exceeds its size limit.")
    try:
        tree = ast.parse(code, mode="exec")
    except (SyntaxError, ValueError, RecursionError) as exc:
        raise ValueError("Python replay is not valid Python syntax.") from exc
    if len(list(ast.walk(tree))) > 512 or len(tree.body) != 2:
        raise ValueError("Python replay exceeds structural limits.")

    imported, block = tree.body
    if not isinstance(imported, ast.ImportFrom):
        raise TypeError("Only a decimal import is permitted.")
    if (
        imported.module != "decimal"
        or imported.level != 0
        or tuple(alias.name for alias in imported.names) != _DECIMAL_IMPORTS
        or any(alias.asname is not None for alias in imported.names)
    ):
        raise ValueError("Only the approved decimal names may be imported.")

    if (
        not isinstance(block, ast.With)
        or len(block.items) != 1
        or block.items[0].optional_vars is not None
    ):
        raise ValueError("Python replay must use the approved Decimal context.")
    context = block.items[0].context_expr
    if (
        not isinstance(context, ast.Call)
        or not _is_name(context.func, "localcontext")
        or len(context.args) != 1
        or context.keywords
    ):
        raise ValueError("Python replay has an invalid Decimal context.")
    context_args = context.args[0]
    if (
        not isinstance(context_args, ast.Call)
        or not _is_name(context_args.func, "Context")
        or context_args.args
        or [
            (
                keyword.arg,
                keyword.value.value
                if isinstance(keyword.value, ast.Constant)
                else getattr(keyword.value, "id", None),
            )
            for keyword in context_args.keywords
        ]
        != [("prec", 34), ("rounding", "ROUND_HALF_EVEN")]
    ):
        raise ValueError(
            "Python replay must use 34-digit half-even Decimal arithmetic."
        )

    statements = block.body
    if len(statements) < 2:
        raise ValueError("Python replay must assign and print its result.")
    print_statement = statements[-1]
    if not (
        isinstance(print_statement, ast.Expr)
        and isinstance(print_statement.value, ast.Call)
        and _is_name(print_statement.value.func, "print")
        and len(print_statement.value.args) == 1
        and not print_statement.value.keywords
        and _is_name(print_statement.value.args[0], "result")
    ):
        raise ValueError("Python replay must print only its final result.")

    available = {"Decimal"}
    assigned: set[str] = set()
    for statement in statements[:-1]:
        if (
            not isinstance(statement, ast.Assign)
            or len(statement.targets) != 1
            or not isinstance(statement.targets[0], ast.Name)
            or not isinstance(statement.targets[0].ctx, ast.Store)
        ):
            raise ValueError("Python replay permits only simple variable assignments.")
        name = statement.targets[0].id
        if not re.fullmatch(
            r"(?:[a-z]|f_[0-9]+|step_[0-9]+|years_[0-9]+|result)",
            name,
        ):
            raise ValueError("Python replay contains an invalid variable name.")
        if name in available or name in assigned:
            raise ValueError("Python replay reassigns a reserved variable.")
        _validate_expression(statement.value, available)
        assigned.add(name)
        available.add(name)
    if "result" not in assigned:
        raise ValueError("Python replay does not assign its final result.")


def execute_python(code: str) -> PythonExecution:
    """Run only the generated AST subset in an isolated, time-bounded process."""
    try:
        _validate_python(code)
    except (ValueError, TypeError, RecursionError) as exc:
        return PythonExecution(None, None, str(exc))

    env = {
        key: os.environ[key]
        for key in ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP")
        if key in os.environ
    }
    try:
        with tempfile.TemporaryDirectory(prefix="finproof-python-") as cwd:
            completed = subprocess.run(
                [sys.executable, "-I", "-S", "-c", _RUNNER],
                input=code,
                capture_output=True,
                text=True,
                timeout=_TIMEOUT_SECONDS,
                cwd=cwd,
                env=env,
                close_fds=True,
                start_new_session=(os.name == "posix"),
                check=False,
            )
    except subprocess.TimeoutExpired:
        return PythonExecution(
            None, None, "Server Python replay exceeded its 2-second time limit."
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return PythonExecution(
            None, None, f"Server Python replay could not start: {type(exc).__name__}."
        )

    if completed.returncode != 0:
        return PythonExecution(
            None, None, "Server Python replay failed in the restricted runtime."
        )
    output = completed.stdout
    numeric_output = output.removesuffix("\n")
    if (
        not output.endswith("\n")
        or len(output) > _MAX_OUTPUT_CHARS
        or "\n" in numeric_output
        or not re.fullmatch(
            r"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[Ee][+-]?[0-9]+)?",
            numeric_output,
        )
    ):
        return PythonExecution(
            None, None, "Server Python replay returned an invalid numeric output."
        )
    try:
        value = Decimal(numeric_output)
    except (DecimalException, ValueError):
        return PythonExecution(
            None, None, "Server Python replay returned an invalid Decimal."
        )
    if not value.is_finite():
        return PythonExecution(
            None, None, "Server Python replay returned a non-finite result."
        )
    return PythonExecution(output, value)
