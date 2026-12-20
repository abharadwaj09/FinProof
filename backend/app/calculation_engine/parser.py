"""Bounded recursive descent for calls over opaque fact identifiers."""

import re
from dataclasses import dataclass

TOKEN = re.compile(r"[a-zA-Z0-9_-]+|[(),]|\s+")
OPERATIONS = {
    "add",
    "subtract",
    "multiply",
    "divide",
    "percent_change",
    "cagr",
    "average",
    "ratio",
    "margin",
}


class ProgramError(ValueError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


@dataclass(frozen=True)
class Call:
    op: str
    args: tuple["Call | str", ...]

    def references(self) -> tuple[str, ...]:
        return tuple(
            key
            for arg in self.args
            for key in (arg.references() if isinstance(arg, Call) else (arg,))
        )


def parse(program: str, max_depth: int = 12) -> Call:
    if len(program) > 4096:
        raise ProgramError("program_limit", "Program exceeds 4096 characters.")
    tokens = []
    offset = 0
    while offset < len(program):
        token = TOKEN.match(program, offset)
        if not token:
            raise ProgramError("syntax", f"Unexpected character at position {offset}.")
        offset = token.end()
        if not token[0].isspace():
            tokens.append(token[0])
    if len(tokens) > 512:
        raise ProgramError("program_limit", "Too many tokens.")
    pos = 0

    def peek():
        return tokens[pos] if pos < len(tokens) else None

    def expression(depth):
        nonlocal pos
        name = peek()
        if name in (None, "(", ")", ",") or not any(c.isalnum() for c in name):
            raise ProgramError("syntax", "Expected an operation or fact ID.")
        pos += 1
        if peek() != "(":
            if name.isdecimal():
                raise ProgramError("syntax", "Numeric literals are not allowed.")
            return name
        if depth >= max_depth:
            raise ProgramError("depth_limit", "Program exceeds the nesting limit.")
        if name not in OPERATIONS:
            raise ProgramError("unknown_operation", "Unknown operation.")
        pos += 1
        args = []
        if peek() != ")":
            args.append(expression(depth + 1))
            while peek() == ",":
                pos += 1
                args.append(expression(depth + 1))
        if peek() != ")":
            raise ProgramError("syntax", "Expected a closing parenthesis.")
        pos += 1
        if len(args) < 2 or (name != "average" and len(args) != 2):
            raise ProgramError(
                "arity", "Expected two arguments, or at least two for average."
            )
        if name in {"cagr", "percent_change"} and any(
            isinstance(a, Call) for a in args
        ):
            raise ProgramError(
                "period_operands", "Growth operations require direct fact IDs."
            )
        return Call(name, tuple(args))

    root = expression(0)
    if not isinstance(root, Call) or peek() is not None:
        raise ProgramError("syntax", "Expected a single complete call.")
    return root
