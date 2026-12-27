import re
from collections.abc import Sequence
from decimal import ROUND_HALF_EVEN, localcontext
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from .calculation_engine import evaluator
from .calculation_engine.parser import Call, ProgramError, parse
from .calculation_python import execute_python, generate_calculation_python
from .config import calculation_depth
from .disclosures import FootnoteFactProxy
from .documents import DB, Problem, SessionID, owned
from .models import DisclosureItem, Document, Fact
from .narrative import NarrativeClaim, NarrativeStatus
from .pipeline import UploadError
from .storage import pdf_source
from .verification.checks import Check, Sources, read_sources, status, verify


class Program(BaseModel):
    document_id: str | None = None
    document_ids: list[str] | None = Field(default=None, max_length=10)
    program: str


class Operand(BaseModel):
    fact_id: str
    document_id: str | None = None
    company: str | None = None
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
    section_id: str | None = None
    restated: bool = False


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
    section_id: str | None = None
    restated: bool = False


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
    python_code: str | None = None
    python_output: str | None = None
    python_replay_status: Literal["matched", "mismatch", "execution_error"] | None = (
        None
    )
    narrative_status: NarrativeStatus | None = "not_requested"
    narrative_answer: str | None = None
    narrative_claims: list[NarrativeClaim] = Field(default_factory=list)
    legal_disclaimer: str | None = None
    restatement_notices: list[str] = Field(default_factory=list)


router = APIRouter(tags=["Calculations"])


@router.post(
    "/calculate", responses={code: {"model": Problem} for code in (404, 409, 422)}
)
def calculate(body: Program, session_id: SessionID, db: DB) -> Answer:
    raw_ids = list(body.document_ids or [])
    if body.document_id:
        if raw_ids and body.document_id not in raw_ids:
            raise UploadError(
                422, "invalid_request", "Conflicting document_id and document_ids."
            )
        if not raw_ids:
            raw_ids = [body.document_id]
    deduped = list(dict.fromkeys(d for d in raw_ids if d))
    if not deduped:
        raise UploadError(422, "invalid_request", "Select at least one document.")
    if len(deduped) > 5:
        raise UploadError(
            422, "too_many_documents", "Select at most 5 documents per calculation."
        )
    documents = [owned(did, session_id, db) for did in deduped]
    for doc in documents:
        if doc.status != "ready":
            raise UploadError(409, "not_ready", "Wait for extraction to finish.")
    return run_program(body, documents if len(documents) > 1 else documents[0], db)


def run_program(
    body: Program,
    document: Document | Sequence[Document],
    db: DB,
    *,
    allow_restated: bool = False,
) -> Answer:
    try:
        tree = parse(body.program, calculation_depth())
    except ProgramError as exc:
        raise UploadError(422, exc.code, str(exc)) from exc

    return execute(
        body.program,
        tree,
        document,
        load_facts(document, db, set(tree.references())),
        allow_restated=allow_restated,
    )


def load_facts(
    document: Document | Sequence[Document], db: DB, keys: set[str]
) -> dict[str, Fact | FootnoteFactProxy]:
    docs = [document] if isinstance(document, Document) else list(document)
    doc_ids = [d.document_id for d in docs]
    doc_by_id = {d.document_id: d for d in docs}
    out: dict[str, Fact | FootnoteFactProxy] = {
        f.fact_id: f
        for f in db.scalars(
            select(Fact).where(Fact.document_id.in_(doc_ids), Fact.fact_id.in_(keys))
        )
    }
    missing_keys = set(keys) - set(out)
    if missing_keys:
        for item in db.scalars(
            select(DisclosureItem).where(
                DisclosureItem.document_id.in_(doc_ids),
                DisclosureItem.disclosure_id.in_(missing_keys),
                DisclosureItem.evidence_type == "footnote_table_cell",
                DisclosureItem.numeric_value.is_not(None),
            )
        ):
            parent = doc_by_id[item.document_id]
            out[item.disclosure_id] = FootnoteFactProxy(
                item,
                parent.company,
                reporting_basis=parent.accounting_basis or "unspecified",
                period_end_date=parent.fiscal_period_end,
            )
    return out


def _step_label(
    step: evaluator.EvalStep,
    facts: dict[str, Fact],
    prior: dict[str, evaluator.EvalStep],
) -> str:
    def arg_name(ref: str) -> str:
        if ref in prior:
            return prior[ref].step_id.upper()
        if ref.startswith("const(") and ref.endswith(")"):
            inner = ref[6:-1]
            parts_c = inner.split(",", 1)
            if len(parts_c) == 2:
                val, unit = parts_c
                return f"{val} {unit}" if unit != "scalar" else val
            return ref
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
    document: Document | Sequence[Document],
    facts: dict[str, Fact],
    sources: Sources | None = None,
    *,
    allow_restated: bool = False,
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
    docs = [document] if isinstance(document, Document) else list(document)
    allowed_doc_ids = {d.document_id for d in docs}

    def _pdf_for_doc(did: str):
        if did not in allowed_doc_ids:
            raise FileNotFoundError("Unauthorized document reference")
        return pdf_source(did)

    checks = verify(
        tree,
        facts,
        _pdf_for_doc if len(docs) > 1 else pdf_source(docs[0].document_id),
        outcome.value if isinstance(outcome, evaluator.Result) else None,
        sources=sources,
        result_units=(outcome.result_type, outcome.unit)
        if isinstance(outcome, evaluator.Result)
        else None,
        expected_steps=steps_out if steps_out else None,
        allow_restated=allow_restated,
    )
    verdict = status(checks)
    python_code = None
    python_output = None
    python_replay_status = None
    error = None
    if isinstance(outcome, evaluator.Result) and verdict != "insufficient_evidence":
        try:
            python_code = generate_calculation_python(tree, facts, outcome.unit)
            replay = execute_python(python_code)
        except (
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            ArithmeticError,
            RecursionError,
        ):
            replay = None
        if replay is None:
            python_replay_status = "execution_error"
            checks.append(
                Check(
                    "python_replay",
                    False,
                    "Could not generate a safe server-side Python replay for this calculation.",
                )
            )
            error = Problem(
                code="python_replay_failed",
                message="The server-side Python replay could not be generated safely.",
            )
        else:
            python_output = replay.output
            if replay.error is not None or replay.value is None:
                python_replay_status = "execution_error"
                detail = (
                    replay.error or "The Python runtime returned no numeric result."
                )
                checks.append(Check("python_replay", False, detail))
                error = Problem(code="python_replay_failed", message=detail)
            elif replay.value != outcome.value:
                python_replay_status = "mismatch"
                checks.append(
                    Check(
                        "python_replay",
                        False,
                        "The server-executed Python Decimal result does not exactly match the calculation engine.",
                    )
                )
                error = Problem(
                    code="python_replay_mismatch",
                    message="The independent Python replay did not match the calculation engine.",
                )
            else:
                python_replay_status = "matched"
                checks.append(
                    Check(
                        "python_replay",
                        True,
                        "The exact displayed Python ran on the server; its 34-digit Decimal result exactly matches the calculation engine.",
                    )
                )
        verdict = status(checks)
    result = None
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
        elif outcome.unit == "days":
            with localcontext(rounding=ROUND_HALF_EVEN):
                answer = f"{outcome.value:.2f} days"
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
            Operand.model_validate(
                {
                    **vars(f),
                    "value": str(f.value),
                    "document_id": getattr(f, "document_id", None),
                    "company": getattr(f, "company", None),
                    "section_id": (getattr(f, "qualifiers", None) or {}).get(
                        "section_id"
                    ),
                    "restated": bool(getattr(f, "restated", False)),
                }
            )
            for f in rows
        ],
        citations=[
            Citation.model_validate(
                {
                    **vars(f),
                    "section_id": (getattr(f, "qualifiers", None) or {}).get(
                        "section_id"
                    ),
                    "restated": bool(getattr(f, "restated", False)),
                }
            )
            for f in rows
        ],
        steps=steps_out,
        python_code=python_code,
        python_output=python_output,
        python_replay_status=python_replay_status,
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
