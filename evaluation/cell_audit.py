"""Replay archived answers with local storage. Run with PYTHONPATH=.:backend:evaluation/multi_company."""

import json
import os
from contextlib import nullcontext
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ask import PlanCache
from app.calculation_engine.parser import parse
from app.main import create_app
from app.models import Base, Fact
from app.pipeline import process, register
from app.verification.recompute import recompute
from evaluation.custom_tests import compare
from evaluation.multi_company import freeze

OUT = Path(__file__).parent / "cells"


def cell(text):
    clean = "".join(text.split()).replace(",", "").replace("$", "").replace("−", "-")
    if clean in ("—", "–", "-"):
        return Decimal(0)
    if clean.startswith("(") and clean.endswith(")"):
        clean = "-" + clean[1:-1]
    return Decimal(clean)


def check(pdf, refs, facts, formula, number):
    if not refs or number is None:
        return "Missing result or citation"
    ids = [c["fact_id"] for c in refs]
    tree = parse(formula) if formula else None
    if (tree and tuple(ids) != tree.references()) or (not tree and len(ids) != 1):
        return "Operand list differs"
    for ref in refs:
        fact = facts[ref["fact_id"]]
        try:
            text = freeze.read(pdf[ref["pdf_page_index"]], ref["bbox"])
            if cell(text) != fact.value or cell(fact.raw_text) != fact.value:
                return f"{text!r} differs from {fact.value}"
        except (IndexError, ValueError, ArithmeticError):
            return "Missing or non-numeric PDF cell"
    f = facts[ids[0]]
    value = recompute(tree, facts)[0] if tree else f.value * f.scale
    if value != Decimal(number):
        return f"Recomputed {value} differs from {number}"
    return None


def audit(name, pdf, recorded, current, captured, facts):
    checks, differences, gains = {}, {}, {}
    for before, after, reply in zip(recorded, current, captured, strict=True):
        key = before["id"]
        assert key == after["id"]
        changes = {
            k: [before.get(k), after.get(k)]
            for k in ("answer", "number", "unit", "result", "pages", "evidence")
            if before.get(k) != after.get(k)
        }
        if changes:
            differences[key] = changes
        if before["correct"] and not after["correct"]:
            raise RuntimeError(f"Regression {key}")
        if not after["correct"] or after.get("correct_refusal") or after.get("refused"):
            continue
        refs = reply["citations"]
        reason = check(
            pdf, refs, facts, reply["formula"], (reply["result"] or {}).get("value")
        )
        if "pages" in changes or "evidence" in changes:
            reason = "Archived citation changed"
        target = checks if before["correct"] else gains
        target[key] = reason
    hits = list(checks.values()).count(None)
    data = {
        "correct": sum(q["correct"] for q in current),
        "total": len(current),
        "precision": f"{hits}/{len(checks)}",
        "checks": checks,
        "replay_only": gains,
        "differences": differences,
    }
    print(
        name,
        data["correct"],
        "/",
        len(current),
        "cells",
        data["precision"],
        "misses",
        {k: v for k, v in checks.items() if v},
        "replay only",
        gains,
        "changes",
        differences,
        flush=True,
    )
    return data


def all_facts(client):
    with Session(client.app.state.engine) as db:
        return {f.fact_id: f for f in db.scalars(select(Fact).order_by(Fact.fact_id))}


def apple(version, questions, client):
    engine = client.app.state.engine
    with compare.PDF.open("rb") as stream:
        doc = register(engine, "benchmark", stream, compare.PDF.name, "Apple Inc.")
    process(engine, doc.document_id)
    facts = all_facts(client)
    pdf = freeze.pages(compare.PDF)
    cache = PlanCache()
    for system in ("C", "D"):
        with (
            patch.dict(os.environ),
            compare.finproof() if system == "C" else nullcontext() as systems,
        ):
            current, captured = [], []
            name = f"{version}-{system}"
            archived = json.loads((compare.OUT / f"{name}.json").read_text())["rows"]
            for q in questions:
                text = q["question"]
                if system == "C":
                    reply = systems["C"](text)
                    _, plan, _ = cache.get_plan(doc, text, list(facts.values()))
                    rows = [facts[i] for i in plan.ids] if reply.get("number") else []
                    refs = [vars(f) for f in rows]
                    if rows:
                        assert reply["evidence"] == [
                            f"{f.metric_raw} {f.period} {f.raw_text}" for f in rows
                        ]
                        assert reply["pages"] == [f.printed_page_number for f in rows]
                    captured.append(
                        {
                            "citations": refs,
                            "formula": plan.formula,
                            "result": {"value": reply.get("number")},
                        }
                    )
                else:
                    response = client.post(
                        "/ask",
                        headers={"X-Session-Id": "benchmark"},
                        json={"document_id": doc.document_id, "question": text},
                    )
                    response.raise_for_status()
                    data = response.json()
                    captured.append(data)
                    result = data["result"] or {}
                    reply = {
                        "answer": data["answer"],
                        "number": result.get("value"),
                        "unit": result.get("unit"),
                        "refused": not result,
                        "status": data["status"],
                        "pages": [c["printed_page_number"] for c in data["citations"]],
                        "evidence": [
                            f"{f['metric_raw']} {f['period']} {f['raw_text']}"
                            for f in data["operands"]
                        ],
                    }
                current.append(compare.assess(q, dict(reply, latency_ms=0)))
            yield name, audit(name, pdf, archived, current, captured, facts)


def main():
    from evaluation.multi_company import run as multi

    results = {}
    for split in ("v1", "v2", "development", "test", "stretch"):
        with TemporaryDirectory() as tmp:
            os.environ.update(
                DATABASE_URL=f"sqlite:///{tmp}/audit.db",
                UPLOAD_DIR=tmp,
                STORAGE_BACKEND="local",
                PYTHON_DOTENV_DISABLED="1",
                SEED_ON_START="false",
                LLM_API_KEY="",
                LLM_PROVIDER="",
                LLM_MODEL="",
            )
            with TestClient(create_app()) as client:
                Base.metadata.create_all(client.app.state.engine)
                if split in ("v1", "v2"):
                    questions = compare.frozen() if split == "v1" else compare.verify()
                    results.update(apple(split, questions, client))
                    continue
                saved = {
                    r["filing"]: r["questions"]
                    for r in map(
                        json.loads,
                        (multi.HERE / f"{split}-results.jsonl")
                        .read_text()
                        .splitlines(),
                    )
                }
                captured = []

                def capture(response, captured=captured):
                    if response.request.url.path == "/ask":
                        response.read()
                        captured.append(response.json())

                client.event_hooks["response"].append(capture)
                for name in multi.preflight(split):
                    captured.clear()
                    current = multi.evaluate(client, name)["questions"]
                    results[name] = audit(
                        name,
                        freeze.pages(multi.report(name)),
                        saved[name],
                        current,
                        captured,
                        all_facts(client),
                    )
    for k, n in (("v1-D", 32), ("v2-D", 35), ("jnj-2024", 10)):
        if results[k]["correct"] < n:
            raise RuntimeError(f"Regression {k}")
    OUT.mkdir(exist_ok=True)
    for group, keys in (("apple", list(results)[:4]), ("filings", list(results)[4:])):
        (OUT / f"{group}.json").write_text(
            json.dumps({k: results[k] for k in keys}, indent=2, ensure_ascii=False)
            + "\n"
        )


if __name__ == "__main__":
    main()
