"""Validate the frozen reference data without importing the question pipeline."""

import json
import re
from decimal import Decimal

from evaluation.custom_tests.check import HERE, PDF, digest, read_pages

KEY2 = HERE / "questions_v2.jsonl"


def verify():
    if (
        digest(KEY2) != (HERE / "questions_v2.sha256").read_text().split()[0]
        or digest(PDF) != json.loads((HERE / "frozen.json").read_text())["pdf"]
    ):
        raise ValueError("Holdout key or source PDF changed")
    pages = read_pages(PDF)
    rows = list(map(json.loads, KEY2.read_text().splitlines()))
    if len(rows) < 25 or len({r["question"] for r in rows}) != len(rows):
        raise ValueError("Duplicate or missing questions")
    for r in rows:
        if r["expected_value"] is None:
            if r["expected_status"] != "insufficient_evidence" or r["reference"]:
                raise ValueError(r["id"])
            continue
        label, year, op = r["reference"]
        lines = pages[r["source_page"]]

        def cell(name, period, lines=lines):
            start = lines.index(name)
            years = [int(s) for s in lines[:start] if re.fullmatch(r"20\d\d", s)]
            if "In millions" not in lines[2] or len(years) != len(set(years)):
                raise ValueError("Ambiguous header")
            raw = lines[start + 1 + years.index(period)]
            return Decimal(raw.replace(",", "").replace("(", "-").replace(")", ""))

        amount = cell(label, year)
        if op == "margin":
            amount = 100 * amount / cell("Total net sales", year)
        elif op in ("change", "growth"):
            prior = cell(label, year - 1)
            amount -= prior
            if op == "growth":
                amount = 100 * amount / prior
        elif op != "lookup":
            raise ValueError(op)
        unit = (
            "percent"
            if op in ("growth", "margin")
            else "USD per share"
            if label == "Diluted"
            else "USD millions"
        )
        if unit != r["expected_unit"] or abs(
            amount - Decimal(r["expected_value"])
        ) > Decimal(r["tolerance"]):
            raise ValueError((r["id"], amount, r["expected_value"]))
    return rows


if __name__ == "__main__":
    rows = verify()
    print(
        len(rows),
        "questions,",
        sum(r["expected_value"] is not None for r in rows),
        "numeric references checked",
        digest(KEY2),
    )
