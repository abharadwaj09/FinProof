"""Pin all inputs, seal predictions in memory before scoring, preserve each miss."""

import argparse
import hashlib
import json
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from pathlib import Path

from evaluation.finqa_qa import predict
from evaluation.finqa_retrieval import DIGEST

PINS = {
    "train": "49f237eb9779b569473b26b08048867d04635a7cc39ad6a7a5664c55bb428db6",
    "dev": DIGEST,
    "test": "831dbfb2e785dbc227f895ce3f24046433467aec67b09db2bd6ac7692a8a30dc",
}
# Filings already used in this repository, including common ticker variants.
LOCAL = {"AAPL", "MSFT", "WMT", "JPM", "JNJ", "XOM", "INFY"}


def load(folder, split):
    raw = (folder / f"{split}.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != PINS[split]:
        raise ValueError(f"Unexpected {split} digest")
    return json.loads(raw, parse_float=Decimal)


def ticker(row):
    return row["id"].partition("/")[0].upper()


def generate(rows):
    return [
        predict(r["qa"]["question"], r["table"], r["pre_text"] + r["post_text"])
        for r in rows
    ]


def grade(row, prediction):
    expected = row["qa"]["exe_ans"]
    numeric = isinstance(expected, (int, Decimal)) and not isinstance(expected, bool)
    if not numeric and expected not in ("yes", "no"):
        raise ValueError("Unexpected reference type")
    answer = prediction.get("answer")
    if answer is None:
        outcome = "refused"
    else:
        with localcontext() as ctx:
            ctx.prec = 64
            rounded = Decimal(answer).quantize(
                Decimal("0.00001"), rounding=ROUND_HALF_EVEN
            )
        outcome = "correct" if numeric and rounded == expected else "wrong"
    return {
        "id": row["id"],
        "expected": str(expected),
        "numeric": numeric,
        "outcome": outcome,
        **prediction,
    }


def counts(rows):
    return {
        "total": len(rows),
        **{
            key: sum(r["outcome"] == key for r in rows)
            for key in ("correct", "wrong", "refused")
        },
    }


def run(folder, split):
    rows = load(folder, split)
    if len({r["id"] for r in rows}) != len(rows):
        raise ValueError("Duplicate question IDs")
    predictions = generate(rows)
    records = [grade(r, p) for r, p in zip(rows, predictions, strict=True)]
    numeric = [r for r in records if r["numeric"]]
    summary = {
        "split": split,
        "sha256": PINS[split],
        "all": counts(records),
        "numerical": counts(numeric),
    }
    if split == "test":
        dev = {ticker(r) for r in load(folder, "dev")}
        train = {ticker(r) for r in load(folder, "train")}
        for key, seen in [
            ("outside_dev_and_local", dev | LOCAL),
            ("outside_train_dev_and_local", dev | train | LOCAL),
        ]:
            subset = [r for r in numeric if ticker(r) not in seen]
            summary[key] = {
                "tickers": sorted({ticker(r) for r in subset}),
                **counts(subset),
            }
    return summary, records


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("split", choices=("test", "dev"))
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new output directory.")
    summary, records = run(args.folder, args.split)
    args.output.mkdir(parents=True)
    report = json.dumps(summary, indent=2) + "\n"
    (args.output / "summary.json").write_text(report)
    (args.output / "questions.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in records)
    )
    print(report, end="")
