"""Evaluation-only FinQA adapter. No annotation or document identity inputs."""

import re
from dataclasses import dataclass
from decimal import Decimal

from app.calculation_engine.evaluator import Failure, evaluate
from app.calculation_engine.parser import parse
from app.metrics import parse_value
from app.models import Fact
from app.retrieval import terms, vector
from app.verification.recompute import recompute
from evaluation.finqa_retrieval import retrieve

YEAR = re.compile(r"(?:19|20)\d{2}(?!\d)")
CHANGE = re.compile(
    r"\b(change|growth|grow|grew|rise|rose|increas\w*|decreas\w*|declin\w*|difference|fell|drop\w*|return)\b"
)
PERCENT = re.compile(r"%|\b(percent\w*|rate|growth|return)\b")
NOISE = {
    "million",
    "millions",
    "billion",
    "billions",
    "thousand",
    "thousands",
    "dollar",
    "dollars",
    "year",
    "years",
    "ended",
    "fiscal",
    "period",
    "total",
    "amount",
    "change",
    "percentage",
    "percent",
    "average",
    "increase",
    "decrease",
    "between",
    "much",
    "by",
}


@dataclass(frozen=True)
class Cell:
    key: str
    label: str
    year: str | None
    raw: str
    value: Decimal
    kind: str


class Refusal(ValueError):
    pass


def number(raw):
    # FinQA repeats accounting negatives and percentages in parentheses.
    text = raw.strip().replace("$", "").strip()
    duplicate = re.fullmatch(r"(-?[\d,.]+)(%?)\s*\(\s*([\d,.]+)\s*%?\s*\)", text)
    if duplicate and duplicate[1].lstrip("-") == duplicate[3]:
        text = duplicate[1] + duplicate[2]
    if text == "2014" or not re.search(r"\d", text):
        # Normalized FinQA tables also encode an em dash as the string 2014.
        return None
    value = parse_value(text)
    if value is None:
        return None
    return (value / 100, "fraction") if "%" in text else (value, "printed")


def evidence(table, text, hits):
    for i, row in enumerate(table[1:], 1):
        if f"table_{i}" not in hits or len(row) != len(table[0]):
            continue
        for j, raw in enumerate(row[1:], 1):
            amount = number(raw)
            if amount is None:
                continue
            label = row[0] + " " + table[0][j]
            years = set(YEAR.findall(label))
            if len(years) <= 1:
                yield Cell(f"R{i}C{j}", label, next(iter(years), None), raw, *amount)
    for i, line in enumerate(text):
        if f"text_{i}" not in hits:
            continue
        # Admit a single unambiguous year and figure per prose clause.
        for j, part in enumerate(
            re.split(r";|\b(?:versus|compared (?:to|with))\b", line)
        ):
            years = YEAR.findall(part)
            numbers = list(
                re.finditer(r"(?<![\w.])-?\d[\d,]*\.?\d*%?", YEAR.sub(" ", part))
            )
            if len(years) == 1 and len(numbers) == 1:
                raw = numbers[0][0].rstrip(".,")
                if amount := number(raw):
                    yield Cell(f"T{i}P{j}", part, years[0], raw, *amount)


def features(s):
    return vector(
        w for w in terms(YEAR.sub(" ", s)) if w not in NOISE and not w.isdecimal()
    )


def choose(cells, phrase):
    q = features(phrase)
    scores = []
    for c in cells:
        v = features(c.label)
        overlap = len(v & q)
        if overlap:
            scores.append((overlap * overlap / len(v), c))
    if not scores:
        raise Refusal("no matching label")
    best = max(s for s, _ in scores)
    winners = [c for s, c in scores if s == best]
    if len(winners) != 1:
        raise Refusal("ambiguous label")
    return winners[0]


def plan(question, cells):
    q = question.lower()
    years = sorted(set(YEAR.findall(q)))
    if re.search(
        r"\b(if|assuming|assume|would|projected|cagr|compound|annualized)\b", q
    ):
        raise Refusal("unsupported intent")
    if re.search(r"\b(average|mean)\b", q) and len(years) == 2 and not CHANGE.search(q):
        start, end = map(int, years)
        if end - start > 12:
            raise Refusal("range too long")
        years = list(map(str, range(start, end + 1)))
        op = "average"
    elif CHANGE.search(q):
        if len(years) == 1:
            years.insert(0, str(int(years[0]) - 1))
        if len(years) != 2:
            raise Refusal("missing period pair")
        op = "growth" if PERCENT.search(q) else "subtract"
    elif len(years) == 2 and re.search(r"\b(sum|combined|total)\b", q):
        op = "add"
    else:
        if len(years) > 1:
            raise Refusal("unsupported period comparison")
        pool = [c for c in cells if not years or c.year == years[0]]
        split = re.split(
            r"\b(?:as a percentage of|as a percent of|divided by|relative to|as a proportion of)\b",
            q,
            maxsplit=1,
        )
        if len(split) == 1 and PERCENT.search(q):
            match = re.search(
                r"percent(?:age)? of (.+?) (?:was|were|is|are|came from|comes from|represents?|attributable to) (.+)",
                q,
            )
            if match:
                split = [match[2], match[1]]
        if len(split) == 2:
            return "divide", [choose(pool, part) for part in split]
        if PERCENT.search(q) or "ratio" in q or "average" in q:
            raise Refusal("missing comparison labels")
        return "lookup", [choose(pool, q)]
    selected = [choose([c for c in cells if c.year == y], q) for y in reversed(years)]
    if len({frozenset(features(c.label)) for c in selected}) != 1:
        raise Refusal("different period labels")
    return op, selected


def execute(op, selected):
    if (
        len({c.key for c in selected}) != len(selected)
        or len({c.kind for c in selected}) != 1
    ):
        raise Refusal("incompatible operands")
    if op == "lookup":
        return selected[0].key, selected[0].value
    keys = [c.key for c in selected]
    program = (
        f"divide(subtract({keys[0]},{keys[1]}),{keys[1]})"
        if op == "growth"
        else f"{op}({','.join(keys)})"
    )
    # FinQA expects arithmetic in printed units. These are not typed PDF facts.
    facts = {
        c.key: Fact(
            fact_id=c.key, value=c.value, raw_text=c.raw, scale=1, fact_type="ratio"
        )
        for c in selected
    }
    tree = parse(program)
    answer = evaluate(tree, facts)
    if isinstance(answer, Failure):
        raise Refusal(answer.code)
    if recompute(tree, facts)[0] != answer.value:
        raise Refusal("arithmetic mismatch")
    return program, answer.value


def predict(question, table, text):
    hits = retrieve(question, table, text)
    try:
        op, selected = plan(question, list(evidence(table, text, hits)))
        program, value = execute(op, selected)
        return {
            "program": program,
            "answer": str(value),
            "raw": {c.key: c.raw for c in selected},
            "hits": hits,
        }
    except Refusal as e:
        return {"refusal": str(e), "hits": hits}
