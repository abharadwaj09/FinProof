from decimal import ROUND_HALF_EVEN, localcontext
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from .calculation_engine import evaluator
from .calculation_engine.parser import Call, ProgramError, parse
from .config import calculation_depth
from .documents import DB, Problem, SessionID, owned
from .models import Document, Fact
from .pipeline import UploadError
from .storage import pdf_source
from .verification.checks import Check, Sources, read_sources, status, verify


class Program(BaseModel):
    document_id: str
    program: str


class Operand(BaseModel):
    fact_id: str
    metric_raw: str
    metric_normalized: str | None
    period: str
    value: str
    raw_text: str
    scale: int
    currency: str | None
    fact_type: str
    statement: str | None
    section: str | None


class Citation(BaseModel):
    document_id: str
    fact_id: str
    pdf_page_index: int
    printed_page_number: int | None
    bbox: list[float]


class Number(BaseModel):
    value: str
    result_type: Literal["currency", "percent", "ratio", "number"]
    unit: str
    representation: Literal["percentage", "base_units", "fraction", "number"]


class Answer(BaseModel):
    answer: str
    formula: str
    operands: list[Operand]
    citations: list[Citation]
    checks: list[Check]
    status: Literal["verified", "verified_with_caveats", "insufficient_evidence"]
    result: Number | None
    error: Problem | None


router = APIRouter(tags=["Calculations"])


@router.post(
    "/calculate", responses={code: {"model": Problem} for code in (404, 409, 422)}
)
def calculate(body: Program, session_id: SessionID, db: DB) -> Answer:
    document = owned(body.document_id, session_id, db)
    if document.status != "ready":
        raise UploadError(409, "not_ready", "Wait for extraction to finish.")
    return run_program(body, document, db)


def run_program(body: Program, document: Document, db: DB) -> Answer:
    try:
        tree = parse(body.program, calculation_depth())
    except ProgramError as exc:
        raise UploadError(422, exc.code, str(exc)) from exc

    return execute(
        body.program, tree, document, load_facts(document, db, set(tree.references()))
    )


def load_facts(document, db, keys):
    return {
        f.fact_id: f
        for f in db.scalars(
            select(Fact).where(
                Fact.document_id == document.document_id, Fact.fact_id.in_(keys)
            )
        )
    }


def execute(
    program: str,
    tree: Call,
    document: Document,
    facts: dict[str, Fact],
    sources: Sources | None = None,
) -> Answer:
    keys = list(dict.fromkeys(tree.references()))
    rows = [facts[k] for k in keys if k in facts]
    outcome = evaluator.evaluate(tree, facts)
    checks = verify(
        tree,
        facts,
        pdf_source(document.document_id),
        outcome.value if isinstance(outcome, evaluator.Result) else None,
        sources=sources,
        result_units=(outcome.result_type, outcome.unit)
        if isinstance(outcome, evaluator.Result)
        else None,
    )
    verdict = status(checks)
    result = None
    error = None
    if isinstance(outcome, evaluator.Failure):
        error = Problem(code=outcome.code, message=outcome.message)
        answer = error.message
    elif verdict == "insufficient_evidence":
        answer = "Insufficient evidence. Review the failed checks."
    else:
        kind = outcome.result_type
        result = Number(
            value=str(outcome.value),
            result_type=kind,
            unit=outcome.unit,
            representation={
                "percent": "percentage",
                "currency": "base_units",
                "ratio": "fraction",
                "number": "number",
            }[kind],
        )
        answer = f"{result.value} {result.unit}"
        if kind == "percent":
            with localcontext(rounding=ROUND_HALF_EVEN):
                answer = f"{outcome.value:.2f}% (percentage)"
    return Answer(
        answer=answer,
        formula=program,
        checks=checks,
        status=verdict,
        result=result,
        error=error,
        operands=[
            Operand.model_validate({**vars(f), "value": str(f.value)}) for f in rows
        ],
        citations=[Citation.model_validate(f, from_attributes=True) for f in rows],
    )


class Batch(BaseModel):
    document_id: str
    programs: list[str] = Field(min_length=1, max_length=100)


@router.post(
    "/calculate/batch", responses={code: {"model": Problem} for code in (404, 409, 422)}
)
def batch(body: Batch, session_id: SessionID, db: DB) -> list[Answer]:
    doc = owned(body.document_id, session_id, db)
    if doc.status != "ready":
        raise UploadError(409, "not_ready", "Wait for extraction to finish.")
    depth = calculation_depth()
    keys = set()
    entries: list[Call | Answer] = []
    for program in body.programs:
        try:
            tree = parse(program, depth)
            keys.update(tree.references())
            entries.append(tree)
        except ProgramError as exc:
            entries.append(
                Answer(
                    answer=str(exc),
                    formula=program,
                    operands=[],
                    citations=[],
                    checks=[],
                    status="insufficient_evidence",
                    result=None,
                    error=Problem(code=exc.code, message=str(exc)),
                )
            )
    if len(keys) > 900:
        raise UploadError(
            422, "batch_limit", "Use at most 900 distinct facts per batch."
        )
    facts = load_facts(doc, db, keys)
    sources = (
        read_sources(pdf_source(doc.document_id), list(facts.values()))
        if facts
        else None
    )
    return [
        entry
        if isinstance(entry, Answer)
        else execute(program, entry, doc, facts, sources)
        for program, entry in zip(body.programs, entries, strict=True)
    ]
