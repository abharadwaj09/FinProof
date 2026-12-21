"""One paired, local-only comparison. Never publish into the original Lab directory."""

import json
import re
import subprocess
import sys
from datetime import UTC, datetime
from time import perf_counter_ns

from .check import HERE, KEY, PDF, digest, frozen
from .check_v2 import KEY2, verify
from .score import grade
from .systems import finproof

ROOT = HERE.parents[1]
OUT = ROOT / "evaluation/p7b"
BASE = ROOT / "evaluation/results"
BASE_FILES = {
    "C": "20261221T161929704494Z-C.json",
    "D": "20261221T161930263811Z-D.json",
}


def assess(q, reply):
    row = grade(q, reply)
    if (
        q["category"] == "trap"
        and "explain the outflow" in q["note"].lower()
        and row["numeric_correct"]
        and not re.search(
            r"outflow|cash (paid|spent)|payment|negative because",
            row["answer"],
            re.IGNORECASE,
        )
    ):
        row.update(
            correct=False, numeric_correct=False, reason="Missing outflow explanation"
        )
    return row


def counts(rows):
    numeric = [r for r in rows if r["expected_value"] is not None]

    def ratio(items, flag):
        return f"{sum(r[flag] for r in items)}/{len(items)}"

    return {
        "overall": ratio(rows, "correct"),
        "numeric": ratio(numeric, "correct"),
        "over_refusal": ratio(numeric, "refused"),
        "categories": {
            cat: ratio([r for r in rows if r["category"] == cat], "correct")
            for cat in sorted({r["category"] for r in rows})
        },
    }


def record(version, key, questions, system, ask, commit):
    rows = []
    for q in questions:
        start = perf_counter_ns()
        reply = ask(q["question"])
        reply["latency_ms"] = round((perf_counter_ns() - start) / 1_000_000, 3)
        rows.append(assess(q, reply))
    report = {
        "version": version,
        "system": system,
        "parser": "rules",
        "model": None,
        "git_commit": commit,
        "timestamp": datetime.now(UTC).isoformat(),
        "key_hash": digest(key),
        "pdf_hash": digest(PDF),
        "counts": counts(rows),
        "rows": rows,
    }
    with (OUT / f"{version}-{system}.json").open("x") as out:
        json.dump(report, out, indent=2, ensure_ascii=False)
        out.write("\n")


def report():
    for system in ("C", "D"):
        path = BASE / BASE_FILES[system]
        data = json.loads(path.read_text())
        if data["key_hash"] != digest(KEY):
            raise ValueError("Baseline set changed")
        print("v1 before", system, counts(data["rows"]))
    for path in sorted(OUT.glob("*.json")):
        data = json.loads(path.read_text())
        print(path.stem, counts(data["rows"]))
        for row in data["rows"]:
            if not row["correct"]:
                print(row["id"], row["question"], row["answer"], row["reason"])
            elif row["id"] in ("iphone", "other"):
                print(row["id"], row.get("status", "refused"), row["answer"])


def main():
    batches = [("v1", KEY, frozen()), ("v2", KEY2, verify())]
    if {q["question"] for q in batches[0][2]} & {q["question"] for q in batches[1][2]}:
        raise ValueError("Repeated question")
    commit = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()
    OUT.mkdir(exist_ok=False)
    sys.path.insert(0, str(ROOT / "backend"))
    with finproof() as systems:
        for version, key, questions in batches:
            for name in ("C", "D"):
                record(version, key, questions, name, systems[name], commit)
    report()


if __name__ == "__main__":
    main()
