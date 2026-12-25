"""Measure an opt-in fallback on train/dev only. Leave the test adapter unchanged."""

import argparse
import json
import re
from collections import Counter
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

from evaluation.finqa_qa import Cell, Refusal, execute, features, plan, predict
from evaluation.finqa_run import counts, grade, load
from evaluation.narrative import SCALE, YEAR, extract


def metric_terms(phrase):
    # Require substantive overlap beyond common operation and period words.
    phrase = re.sub(
        r"\b(?:rates?|growth|through|during|over|difference|grew|rise|rose|decline|annual|combined|sum|per|approximately|much|did|had|company|compared|end|ending|respectively)\b",
        " ",
        phrase.lower(),
    )
    return features(phrase)


def supplement(question, text, baseline):
    if "refusal" not in baseline or re.search(
        r"\b(?:percentage points?|basis points?|compound|quarter\w*|ratio)\b",
        question,
        re.IGNORECASE,
    ):
        return baseline
    years = set(YEAR.findall(question))
    requested = metric_terms(question)
    if len(years) != 2 or not requested:
        return baseline
    candidates = []
    for hit in baseline["hits"]:
        if not hit.startswith("text_"):
            continue
        i = int(hit[5:])
        operands = extract(text[i], i)
        if not operands:
            continue
        by_key = {o.key: o for o in operands}
        try:
            op, selected = plan(
                question,
                [
                    Cell(o.key, o.metric, o.year, o.raw, o.value, o.unit)
                    for o in operands
                ],
            )
            if op not in {"subtract", "growth", "average", "add"}:
                continue
            sources = [by_key[c.key] for c in selected]
            if len({s.metric for s in sources}) != 1:
                continue
            matched = metric_terms(sources[0].metric)
            if 3 * len(matched & requested) < 2 * len(requested):
                continue
            if op == "add" and abs(int(sources[0].year) - int(sources[1].year)) > 1:
                # A total across a longer range cannot use just the endpoints.
                continue
            if any(
                text[i][s.start : s.end] != s.raw
                or text[i][s.year_start : s.year_start + 4] != s.year
                for s in sources
            ):
                continue
            scales = {s.scale for s in sources}
            desired = {
                SCALE[k.lower()]
                for k in re.findall(
                    r"\b(million|billion|thousand)s?\b", question, re.IGNORECASE
                )
            }
            if len(desired) > 1 or (not desired and len(scales) > 1 and op != "growth"):
                continue
            # A bare dollar amount may inherit a missing caption. Never infer
            # the filing scale from the question or a neighboring amount.
            if 1 in scales and (desired or len(scales) > 1):
                continue
            divisor = next(iter(desired), 1 if op == "growth" else sources[0].scale)
            if sources[0].unit != "USD" and desired:
                continue
            if sources[0].unit == "USD/share" and "per share" not in question.lower():
                continue
            if sources[0].unit == "percent" and op != "growth":
                continue
            cells = [
                Cell(
                    s.key,
                    s.metric,
                    s.year,
                    s.raw,
                    s.value * Decimal(s.scale) / divisor,
                    s.unit,
                )
                for s in sources
            ]
            program, value = execute(op, cells)
        except Refusal:
            continue
        candidates.append(
            {
                "answer": str(value),
                "program": program,
                "operands": [asdict(s) for s in sources],
                "operand_divisor": divisor,
                "hits": baseline["hits"],
            }
        )
    return candidates[0] if len(candidates) == 1 else baseline


def compare(rows):
    predictions = []
    for row in rows:
        query = row["qa"]["question"]
        text = row["pre_text"] + row["post_text"]
        before = predict(query, row["table"], text)
        predictions.append((before, supplement(query, text, before)))
    previous = []
    current = []
    changes = []
    for row, (a, b) in zip(rows, predictions, strict=True):
        old, new = grade(row, a), grade(row, b)
        if old["numeric"]:
            previous.append(old)
            current.append(new)
        if a != b:
            changes.append({"previous": old["refusal"], **new})
    return {
        "before": counts(previous),
        "after": counts(current),
        "changed_all": dict(Counter(c["outcome"] for c in changes)),
    }, changes


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("split", choices=["train", "dev"])
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    summary, changes = compare(load(args.folder, args.split))
    with args.output.open("x") as output:
        for c in changes:
            print(json.dumps(c, default=str), file=output)
    print(json.dumps(summary, indent=2))
