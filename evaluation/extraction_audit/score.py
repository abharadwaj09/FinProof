"""Score a completed audit against the full exported fact population."""

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

ERRORS = (
    "wrong_value",
    "wrong_period",
    "wrong_scale",
    "wrong_metric",
    "wrong_page",
    "wrong_bbox",
)
KEYS = {
    "income": {
        "revenue",
        "cost_of_revenue",
        "gross_profit",
        "operating_income",
        "net_income",
        "eps_basic",
        "eps_diluted",
    },
    "balance": {"total_assets", "total_liabilities", "equity"},
    "cash_flow": {"operating_cash_flow", "capex"},
}


def coverage(facts, statements=()):
    # A missing statement is a possible extraction failure, not evidence of non-applicability.
    presented = {name: set() for name in KEYS}
    for item in statements:
        if item["statement"] in presented:
            presented[item["statement"]].update(item.get("periods", []))
    found = set()
    for fact in facts:
        name = fact.get("statement") or fact.get("table_id", "").split(":")[0]
        metric = fact["metric_normalized"]
        if not name:
            name = next((k for k, metrics in KEYS.items() if metric in metrics), None)
        if name in presented:
            presented[name].add(fact["period"])
            found.add((name, fact["period"], metric))
    years = {f["period"] for f in facts}.union(*presented.values())
    result = {}
    for year in sorted(years):
        cells = {}
        for name, metrics in KEYS.items():
            for metric in sorted(metrics):
                if presented[name] and year not in presented[name]:
                    cells[metric] = "not_applicable"
                elif (name, year, metric) in found:
                    cells[metric] = "present"
                else:
                    cells[metric] = "missing"
        counts = Counter(cells.values())
        total = counts["present"] + counts["missing"]
        result[year] = {
            "present": counts["present"],
            "total": total,
            "fraction": counts["present"] / total if total else None,
            "missing": [m for m, status in cells.items() if status == "missing"],
            "not_applicable": [
                m for m, status in cells.items() if status == "not_applicable"
            ],
            "cells": cells,
        }
    return result


def score(facts, sample, statements=()):
    if not facts or len(sample) != min(50, len(facts)):
        raise ValueError("Expected a full sample of up to 50 facts")
    population = {f["fact_id"] for f in facts}
    seen = set()
    counts = Counter()
    for row in sample:
        key = row["fact_id"]
        if key not in population or key in seen:
            raise ValueError("Unknown or repeated sample ID")
        seen.add(key)
        verdict = row["human_verdict"].strip()
        if verdict not in ("", "correct", *ERRORS):
            raise ValueError(f"Unknown verdict: {verdict}")
        counts[verdict] += 1
    result = {
        "key_metric_coverage": coverage(facts, statements),
        "human_precision": "pending reviewer",
        "remaining": counts[""],
    }
    if not counts[""]:
        n = len(sample)
        result.update(
            human_precision=counts["correct"] / n,
            correct=counts["correct"],
            sample=n,
            by_error={
                e: {
                    "count": counts[e],
                    "error_rate": counts[e] / n,
                    "dimension_precision": 1 - counts[e] / n,
                }
                for e in ERRORS
            },
        )
    return result


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as data:
        return list(csv.DictReader(data))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audit", type=Path)
    parser.add_argument("--facts", type=Path)
    args = parser.parse_args()
    facts_path = args.facts or args.audit.with_name("facts.csv")
    manifest = facts_path.with_name("summary.json")
    statements = (
        json.loads(manifest.read_text())["statements"] if manifest.exists() else []
    )
    print(
        json.dumps(
            score(read(facts_path), read(args.audit), statements),
            indent=2,
        )
    )
