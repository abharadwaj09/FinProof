"""Run with python -m evaluation.custom_tests.run from repository root."""

import argparse
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from time import perf_counter_ns

from .check import HERE, KEY, PDF, digest, frozen
from .retrieval import Index, extract
from .score import grade

ROOT = HERE.parents[1]
RESULTS = ROOT / "evaluation/results"
EMBEDDING = "sentence-transformers/all-MiniLM-L6-v2"


def record(system, ask, questions, parser, model=None, retrieval=None):
    rows = []
    for q in questions:
        start = perf_counter_ns()
        try:
            reply = ask(q["question"])
        except Exception as exc:
            if system not in ("A", "B"):
                raise
            reply = {
                "answer": "Provider error",
                "error": type(exc).__name__,
                "refused": False,
                "evidence": [],
            }
        reply["latency_ms"] = round((perf_counter_ns() - start) / 1000000, 3)
        rows.append(grade(q, reply))
    stamp = datetime.now(UTC)
    result = {
        "system": system,
        "parser": parser,
        "model": model,
        "retrieval": retrieval,
        "git_commit": os.getenv("RENDER_GIT_COMMIT")
        or subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip(),
        "timestamp": stamp.isoformat(),
        "key_hash": digest(KEY),
        "pdf_hash": digest(PDF),
        "rows": rows,
    }
    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / f"{stamp:%Y%m%dT%H%M%S%fZ}-{system}.json"
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    temp.rename(path)
    print(path.name, flush=True)


def retrieval_system(table, method, encoder):
    index = Index(table, encoder)

    def answer(question):
        docs = index.top(question)
        return {**method(question, docs), "evidence": docs}

    return answer


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--llm", action="store_true", help="Only A and B, using provider credentials"
    )
    parser.add_argument("--embeddings", action="store_true")
    args = parser.parse_args()
    questions = frozen()
    encoder = None
    if args.embeddings:
        from sentence_transformers import SentenceTransformer

        encoder = SentenceTransformer(EMBEDDING)
    method = extract
    if args.llm:
        if not all(os.getenv(k) for k in ["LLM_PROVIDER", "LLM_MODEL", "LLM_API_KEY"]):
            raise SystemExit(
                "BLOCKED: configure LLM_PROVIDER, LLM_MODEL and LLM_API_KEY"
            )
        from .llm_baseline import generate

        method = generate
    for letter in ("A", "B"):
        record(
            letter if args.llm else letter + "-extractive",
            retrieval_system(letter == "B", method, encoder),
            questions,
            "LLM" if args.llm else "extractive",
            os.environ["LLM_PROVIDER"] + "/" + os.environ["LLM_MODEL"]
            if args.llm
            else None,
            "BM25" + (" + " + EMBEDDING if encoder else ""),
        )
    if not args.llm:
        sys.path.insert(0, str(ROOT / "backend"))
        from .systems import finproof

        with finproof() as systems:
            for name, ask in systems.items():
                record(name, ask, questions, "rules")


if __name__ == "__main__":
    main()
