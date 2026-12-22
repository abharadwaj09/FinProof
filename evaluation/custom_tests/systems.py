"""Local systems. The worker process owns a disposable database and has no LLM key."""

import os
from contextlib import contextmanager
from tempfile import TemporaryDirectory

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from .check import PDF


@contextmanager
def finproof():
    from app.ask import PlanCache
    from app.calculation_engine.evaluator import Failure, evaluate, operand
    from app.calculation_engine.parser import parse
    from app.config import calculation_depth
    from app.main import create_app
    from app.models import Base, Fact
    from app.pipeline import process, register

    with TemporaryDirectory() as tmp:
        os.environ.update(
            DATABASE_URL=f"sqlite:///{tmp}/benchmark.db",
            UPLOAD_DIR=tmp,
            STORAGE_BACKEND="local",
            LLM_API_KEY="",
            LLM_PROVIDER="",
            LLM_MODEL="",
        )
        with TestClient(create_app()) as client:
            engine = client.app.state.engine
            Base.metadata.create_all(engine)
            with PDF.open("rb") as f:
                doc = register(engine, "benchmark", f, PDF.name, "Apple Inc.")
            process(engine, doc.document_id)
            plans = PlanCache()

            def unverified(question):
                with Session(engine) as db:
                    rows = list(
                        db.scalars(
                            select(Fact)
                            .where(Fact.document_id == doc.document_id)
                            .order_by(Fact.fact_id)
                        )
                    )
                    _, plan, _ = plans.get_plan(doc, question, rows)
                    if plan.clarification:
                        return {
                            "answer": plan.clarification,
                            "refused": True,
                            "evidence": [],
                        }
                    by_id = {r.fact_id: r for r in rows}
                    facts = [by_id[i] for i in plan.ids]
                    result = (
                        evaluate(parse(plan.formula, calculation_depth()), by_id)
                        if plan.formula
                        else operand(facts[0])
                    )
                    if isinstance(result, Failure):
                        return {
                            "answer": result.message,
                            "refused": True,
                            "evidence": [],
                        }
                    return {
                        "answer": f"{result.value} {result.unit}",
                        "number": str(result.value),
                        "unit": result.unit,
                        "refused": False,
                        "pages": [f.printed_page_number for f in facts],
                        "evidence": [
                            f"{f.metric_raw} {f.period} {f.raw_text}" for f in facts
                        ],
                    }

            def verified(question):
                response = client.post(
                    "/ask",
                    headers={"X-Session-Id": "benchmark"},
                    json={"document_id": doc.document_id, "question": question},
                )
                response.raise_for_status()
                data = response.json()
                result = data["result"] or {}
                return {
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

            yield {"C": unverified, "D": verified}
