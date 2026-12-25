import re
from decimal import ROUND_HALF_EVEN, localcontext
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from .calculation_engine import evaluator
from .calculation_engine.parser import Call, ProgramError, parse
from .config import calculation_depth
from .disclosures import FootnoteFactProxy
from .documents import DB, Problem, SessionID, owned
from .models import DisclosureItem, Document, Fact
from .narrative import NarrativeClaim, NarrativeStatus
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
    source_kind: Literal["statement", "footnote"] | None = "statement"
    note_number: str | None = None
    note_title: str | None = None
    subsection_title: str | None = None


class Citation(BaseModel):
    document_id: str
    fact_id: str
    pdf_page_index: int
    printed_page_number: int | None
    bbox: list[float]
    source_kind: Literal["statement", "footnote"] | None = "statement"
    note_number: str | None = None
    note_title: str | None = None
    subsection_title: str | None = None


class Number(BaseModel):
    value: str
    result_type: Literal["currency", "percent", "ratio", "number"]
    unit: str
    representation: Literal[
        "percentage", "percentage_points", "base_units", "fraction", "number"
    ]
    semantic_kind: (
        Literal[
            "monetary",
            "percentage",
            "percentage_points",
            "relative_percentage_change",
            "ratio",
            "number",
        ]
        | None
    ) = None


class Step(BaseModel):
    step_id: str
    op: str
    inputs: list[str]
    label: str
    value: str
    unit: str
    result_type: Literal["currency", "percent", "ratio", "number"]
    fact_ids: list[str]
    depends_on: list[str] = Field(default_factory=list)


class Answer(BaseModel):
    answer: str
    formula: str
    operands: list[Operand]
    citations: list[Citation]
    checks: list[Check]
    status: Literal["verified", "verified_with_caveats", "insufficient_evidence"]
    result: Number | None
    error: Problem | None
    steps: list[Step] = Field(default_factory=list)
    narrative_status: NarrativeStatus | None = "not_requested"
    narrative_answer: str | None = None
    narrative_claims: list[NarrativeClaim] = Field(default_factory=list)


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
    out: dict[str, Fact | FootnoteFactProxy] = {
        f.fact_id: f
        for f in db.scalars(
            select(Fact).where(
                Fact.document_id == document.document_id, Fact.fact_id.in_(keys)
            )
        )
    }
    missing_keys = set(keys) - set(out)
    if missing_keys:
        for item in db.scalars(
            select(DisclosureItem).where(
                DisclosureItem.document_id == document.document_id,
                DisclosureItem.disclosure_id.in_(missing_keys),
                DisclosureItem.evidence_type == "footnote_table_cell",
                DisclosureItem.numeric_value.is_not(None),
            )
        ):
            out[item.disclosure_id] = FootnoteFactProxy(item, document.company)
    return out


def _step_label(
    step: evaluator.EvalStep,
    facts: dict[str, Fact],
    prior: dict[str, evaluator.EvalStep],
) -> str:
    def arg_name(ref: str) -> str:
        if ref in prior:
            return prior[ref].step_id.upper()
        f = facts[ref]
        raw_slug = re.sub(r"[^a-zA-Z0-9 ]+", " ", f.metric_raw).strip()
        name = (f.metric_normalized or raw_slug or ref).replace("_", " ")
        return f"{name} ({f.period})"

    parts = [arg_name(ref) for ref in step.inputs]
    if step.op == "add":
        return " + ".join(parts)
    if step.op == "subtract":
        return f"{parts[0]} − {parts[1]}"
    if step.op == "multiply":
        return f"{parts[0]} × {parts[1]}"
    if step.op in {"divide", "ratio"}:
        return f"{parts[0]} ÷ {parts[1]}"
    if step.op == "margin":
        return f"({parts[0]} ÷ {parts[1]}) × 100"
    if step.op == "percent_change":
        return f"({parts[0]} − {parts[1]}) ÷ {parts[1]} × 100"
    if step.op == "average":
        return f"average({', '.join(parts)})"
    if step.op == "cagr":
        return f"CAGR({parts[0]} → {parts[1]})"
    return f"{step.op}({', '.join(parts)})"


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
    traced = (
        evaluator.evaluate_steps(tree, facts)
        if isinstance(outcome, evaluator.Result)
        else outcome
    )
    steps_out: list[Step] = []
    if isinstance(traced, list):
        prior_map: dict[str, evaluator.EvalStep] = {}
        for s in traced:
            steps_out.append(
                Step(
                    step_id=s.step_id,
                    op=s.op,
                    inputs=list(s.inputs),
                    label=_step_label(s, facts, prior_map),
                    value=str(s.result.value),
                    unit=s.result.unit,
                    result_type=s.result.result_type,
                    fact_ids=list(s.fact_ids),
                    depends_on=list(s.depends_on),
                )
            )
            prior_map[s.step_id] = s
    checks = verify(
        tree,
        facts,
        pdf_source(document.document_id),
        outcome.value if isinstance(outcome, evaluator.Result) else None,
        sources=sources,
        result_units=(outcome.result_type, outcome.unit)
        if isinstance(outcome, evaluator.Result)
        else None,
        expected_steps=steps_out if steps_out else None,
    )
    verdict = status(checks)
    result = None
    error = None
    if isinstance(outcome, evaluator.Failure):
        error = Problem(code=outcome.code, message=outcome.message)
        answer = error.message
        steps_out = []
    elif verdict == "insufficient_evidence":
        answer = "Insufficient evidence. Review the failed checks."
        steps_out = []
    else:
        kind = outcome.result_type
        rep = (
            "percentage_points"
            if outcome.unit == "pp"
            else {
                "percent": "percentage",
                "currency": "base_units",
                "ratio": "fraction",
                "number": "number",
            }[kind]
        )
        sem = (
            "percentage_points"
            if outcome.unit == "pp"
            else (
                "relative_percentage_change"
                if tree.op == "percent_change"
                else {
                    "currency": "monetary",
                    "percent": "percentage",
                    "ratio": "ratio",
                    "number": "number",
                }[kind]
            )
        )
        result = Number(
            value=str(outcome.value),
            result_type=kind,
            unit=outcome.unit,
            representation=rep,
            semantic_kind=sem,
        )
        answer = f"{result.value} {result.unit}"
        if outcome.unit == "pp":
            with localcontext(rounding=ROUND_HALF_EVEN):
                answer = f"{outcome.value:.2f} percentage points"
        elif kind == "percent":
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
        steps=steps_out,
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
