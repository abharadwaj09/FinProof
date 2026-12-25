"""Extract explicit annual series from prose. Offsets refer to the supplied sentence."""

import itertools
import re
from dataclasses import dataclass
from decimal import Decimal

NUMBER = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+"
AMOUNT = re.compile(
    rf"(?<![\w.,])(?P<open>\(\s*)?(?P<sign>[-−]?)\s*(?P<currency>USD\s*|\$\s*)?(?P<number>{NUMBER})(?![\w]|\.\d|,\d)"
    r"(?P<unit>\s*(?:billion|million|thousand|percent\b|%))?(?P<close>\s*\))?(?P<share>\s+per share)?",
    re.IGNORECASE,
)
YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
SCALE = {"billion": 10**9, "million": 10**6, "thousand": 1000}
JOIN = re.compile(
    r"(?:[\s,]|(?:and|versus|vs\.?|compared (?:to|with)|from|to)\b)*", re.IGNORECASE
)
DATE = re.compile(
    r"[\s,]*(?:(?:in|for|at|as of|during)\s+)?(?:the\s+)?(?:fiscal\s+)?(?:years?\s+)?(?:ended\s+)?(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2}\s*,?\s*)?",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Operand:
    sentence: int
    start: int
    end: int
    year_start: int
    raw: str
    metric: str
    year: str
    value: Decimal
    scale: int
    unit: str

    @property
    def key(self):
        return f"T{self.sentence}S{self.start}E{self.end}"


def series(line, index, offset):
    if re.search(
        r"\b(?:less than|more than|at least|up to|quarter\w*|months ended|estimated range)\b",
        line,
        re.IGNORECASE,
    ):
        return []
    if len(line) > 4096:
        return []
    # The normalized corpus sometimes repeats percentages, e.g. 12% ( 12 % ).
    # Mask only equal copies, retaining all offsets into the original string.
    clean = re.sub(
        rf"(?P<n>{NUMBER})\s*%(?P<copy>\s*\(\s*(?P=n)\s*%\s*\))",
        lambda m: m[0][: -len(m["copy"])] + " " * len(m["copy"]),
        line,
    )
    amounts = []
    for m in AMOUNT.finditer(clean):
        unit = (m["unit"] or "").strip().lower()
        if not (unit or m["currency"] or m["share"]):
            continue
        if bool(m["open"]) != bool(m["close"]) or (m["open"] and m["sign"]):
            return []
        value = Decimal(m["number"].replace(",", ""))
        if m["open"] or m["sign"]:
            value = -value
        if unit in ("%", "percent"):
            if m["currency"] or m["share"]:
                return []
            kind = "percent"
            value /= 100
        elif m["currency"]:
            kind = "USD/share" if m["share"] else "USD"
        else:
            kind = "unspecified"
        amounts.append((m, value, kind, SCALE.get(unit, 1)))
    years = [
        y
        for y in YEAR.finditer(line)
        if not any(m.start() <= y.start() < m.end() for m, *_ in amounts)
    ]
    n = len(years)
    if not 2 <= n <= 10 or n != len(amounts) or len({y[0] for y in years}) != n:
        return []
    first = amounts[0][0]
    prefix = line[: min(years[0].start(), first.start())].strip(" ,")
    if not re.search(r"[a-z]", prefix, re.IGNORECASE):
        return []
    if re.search(r"\brespectively\b", line, re.IGNORECASE):
        # Only two separate, parallel lists. Reject competing row labels.
        values = [m for m, *_ in amounts]
        left, right = (
            (years, values) if years[0].start() < first.start() else (values, years)
        )
        if left[-1].end() > right[0].start():
            return []
        if any(
            not JOIN.fullmatch(clean[a.end() : b.start()])
            for group in (left, right)
            for a, b in itertools.pairwise(group)
        ):
            return []
        bridge = clean[left[-1].end() : right[0].start()].strip(" ,")
        if not (
            DATE.fullmatch(bridge + " ")
            or re.fullmatch(
                r"(?:was|were|totaled|amounted to|of)?", bridge, re.IGNORECASE
            )
        ):
            return []
    else:
        for i, (y, (m, *_)) in enumerate(zip(years, amounts, strict=True)):
            if m.end() > y.start() or not DATE.fullmatch(clean[m.end() : y.start()]):
                return []
            if i and not JOIN.fullmatch(line[years[i - 1].end() : m.start()]):
                return []
    units = {kind for _, _, kind, _ in amounts}
    if (
        units == {"USD", "USD/share"}
        and amounts[-1][2] == "USD/share"
        and "respectively" in line.lower()
    ):
        units = {"USD/share"}
    if len(units) != 1 or "unspecified" in units:
        return []
    result = []
    for y, (m, value, _, scale) in zip(years, amounts, strict=True):
        start = m.start() + len(m[0]) - len(m[0].lstrip())
        result.append(
            Operand(
                index,
                offset + start,
                offset + m.end(),
                offset + y.start(),
                line[start : m.end()],
                prefix,
                y[0],
                value,
                scale,
                next(iter(units)),
            )
        )
    return result


def extract(sentence, index):
    return [
        operand
        for part in re.finditer(r"[^;]+", sentence)
        for operand in series(part[0], index, part.start())
    ]
