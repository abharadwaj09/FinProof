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
    "revenue",
    "cost_of_revenue",
    "gross_profit",
    "operating_income",
    "net_income",
    "eps_basic",
    "eps_diluted",
    "total_assets",
    "total_liabilities",
    "equity",
    "operating_cash_flow",
    "capex",
}


def score(facts, sample):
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
    coverage = {}
    for year in sorted({f["period"] for f in facts}):
        found = KEYS & {f["metric_normalized"] for f in facts if f["period"] == year}
        coverage[year] = {
            "present": len(found),
            "total": len(KEYS),
            "fraction": len(found) / len(KEYS),
            "missing": sorted(KEYS - found),
        }
    result = {
        "key_metric_coverage": coverage,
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
    print(
        json.dumps(
            score(
                read(args.facts or args.audit.with_name("facts.csv")), read(args.audit)
            ),
            indent=2,
        )
    )
