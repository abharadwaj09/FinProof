"""Post-hoc breakdown using reference evidence. Does not invoke prediction."""

import json
import sys
from collections import Counter, defaultdict
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from pathlib import Path

from evaluation.finqa_run import load


def audit(rows, records):
    by_id = {r["id"]: r for r in records}
    if (
        len(by_id) != len(records)
        or len(records) != len(rows)
        or set(by_id) != {r["id"] for r in rows}
    ):
        raise ValueError("Missing, duplicated or extraneous prediction")
    reasons = Counter()
    groups = defaultdict(Counter)
    for row in rows:
        record = by_id[row["id"]]
        reference = row["qa"]
        value = reference["exe_ans"]
        if isinstance(value, str):
            continue
        answer = record.get("answer")
        if answer is None:
            outcome = "refused"
            reasons[record["refusal"]] += 1
        else:
            with localcontext() as ctx:
                ctx.prec = 64
                ctx.rounding = ROUND_HALF_EVEN
                outcome = "correct" if round(Decimal(answer), 5) == value else "wrong"
        if outcome != record["outcome"] or value != Decimal(record["expected"]):
            raise ValueError(f"Scoring disagrees for {row['id']}")
        gold = set(reference["gold_inds"])
        if not gold:
            raise ValueError("Missing annotations")
        sources = {key.split("_")[0] for key in gold}
        complete = gold.issubset(record["hits"])
        multi = reference["program"].count("(") > 1
        for key in (
            "numerical",
            "complete" if complete else "incomplete",
            "+".join(sorted(sources)),
            "multiple operations" if multi else "single operation",
        ):
            groups[key][outcome] += 1
    return {
        "numerical_groups": dict(groups),
        "refusal_reasons": dict(reasons.most_common()),
    }


if __name__ == "__main__":
    test = load(Path(sys.argv[1]), "test")
    records = [json.loads(line) for line in Path(sys.argv[2]).read_text().splitlines()]
    print(json.dumps(audit(test, records), indent=2))
