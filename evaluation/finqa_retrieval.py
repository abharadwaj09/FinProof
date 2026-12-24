"""Evaluate retrieval only. Pass the unmodified FinQA development JSON as argument."""

import hashlib
import json
import sys
from pathlib import Path

from app.retrieval import rank

DIGEST = "a847fb7e0d61a3125a1e2909852df6b89f1ee64d2c5ff1bf689e332214deee51"


def retrieve(question, table, text):
    candidates = {f"text_{i}": s for i, s in enumerate(text)}
    for i, row in enumerate(table):
        candidates[f"table_{i}"] = " ".join(table[0] + row)
    keys = list(candidates)
    return [keys[i] for i in rank(question, list(candidates.values()))]


def evaluate(path):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("Use the pinned FinQA development file.")
    rows = json.loads(raw)
    hits = total = covered = 0
    misses = {}
    for row in rows:
        qa = row["qa"]
        top = retrieve(qa["question"], row["table"], row["pre_text"] + row["post_text"])
        gold = set(qa["gold_inds"])
        if not gold:
            raise ValueError("Missing reference evidence")
        hits += len(gold.intersection(top))
        total += len(gold)
        if gold.difference(top):
            misses[row["id"]] = sorted(gold.difference(top))
        else:
            covered += 1
    return {
        "sha256": DIGEST,
        "reference_ids_at_5": [hits, total],
        "complete_evidence_at_5": [covered, len(rows)],
        "missing": misses,
    }


if __name__ == "__main__":
    print(json.dumps(evaluate(Path(sys.argv[1])), indent=2))
