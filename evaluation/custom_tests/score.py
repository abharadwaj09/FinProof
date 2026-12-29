"""Grade responses outside the systems. Preserve original units and text."""

import re
from decimal import Decimal, InvalidOperation

UNITS = {
    "USD": ("USD millions", Decimal("0.000001")),
    "USD thousands": ("USD millions", Decimal(".001")),
    "USD billions": ("USD millions", Decimal(1000)),
    "USD/share": ("USD per share", Decimal(1)),
    "%": ("percent", Decimal(1)),
    "fraction": ("percent", Decimal(100)),
}


def normalize(number, unit, target):
    if number is None or not target:
        return None
    canonical, scale = UNITS.get(unit, (unit, Decimal(1)))
    if canonical != target:
        return None
    raw = number.strip().replace(",", "")
    if raw.startswith("(") and raw.endswith(")"):
        raw = "-" + raw[1:-1]
    try:
        value = Decimal(raw) * scale
    except InvalidOperation:
        return None
    return value if value.is_finite() else None


def grade(q, r):
    value = normalize(r.get("number"), r.get("unit"), q["expected_unit"])
    expected = q["expected_value"]
    numeric = (
        expected is not None
        and not r["refused"]
        and value is not None
        and (value > 0) == (Decimal(expected) > 0)
        and (value < 0) == (Decimal(expected) < 0)
        and abs(value - Decimal(expected)) <= Decimal(q["tolerance"])
    )
    correct = (
        numeric if expected is not None else r["refused"] and r.get("number") is None
    )
    reason = "Incorrect value or unit" if expected else "Expected refusal"
    if r["refused"] and expected:
        reason = "Refused an answerable question"
    if q["category"] == "clarification":
        correct = correct and bool(
            re.search(
                r"which profit|clarify|gross.*operating|operating.*gross",
                r["answer"],
                re.IGNORECASE,
            )
        )
        reason = "Did not clarify profit"
    if q["id"] == "positive" and numeric:
        correct = bool(
            re.search(
                r"outflow|cash (paid|spent)|payment|negative because",
                r["answer"],
                re.IGNORECASE,
            )
        )
        reason = "Missing outflow explanation"
    if r.get("error"):
        correct = False
        reason = r["error"]
    pages = set(r.get("pages", []))
    cited = (
        expected is not None and pages == {q["source_page"]} and bool(r.get("evidence"))
    )
    if cited and "source" in r:
        cited = bool((r["source"] or "").strip()) and all(
            any(
                line.strip() in d["text"] and d["page"] == q["source_page"]
                for d in r["evidence"]
            )
            for line in r["source"].splitlines()
            if line.strip()
        )
    return {
        **q,
        **r,
        "normalized": str(value) if value is not None else None,
        "value_match": numeric,
        "numeric_correct": numeric and correct,
        "correct": correct,
        "reason": None if correct else reason,
        "citation_correct": cited,
    }
