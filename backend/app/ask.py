"""Session-scoped question answering. Cache plans, never answers or evidence."""

import re
import unicodedata
from collections import OrderedDict
from datetime import date
from decimal import Decimal
from hashlib import sha256
from threading import Lock
from time import monotonic
from uuid import uuid4

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import select

from .calculate import Answer, Citation, Number, Operand, Program, run_program
from .calculation_engine.evaluator import Failure, operand
from .documents import DB, Problem, SessionID, owned, readable
from .footnotes import Footnote, links
from .metrics import normalize, taxonomy
from .models import Document, Fact, QueryTrace
from .pipeline import UploadError, session_key
from .question_parser.llm import LLMParser, configuration
from .question_parser.rules import LATEST, Catalog, Parsed
from .resolution import resolve
from .storage import pdf_source
from .verification.checks import Check, verify_lookup
from .verification.question import question_check

TAXONOMY_VERSION = sha256(repr(taxonomy).encode()).hexdigest()
PARSER_VERSION = "ask-v3"
KNOWN = set().union(*taxonomy.values())
router = APIRouter(
    tags=["Questions"], responses={404: {"model": Problem}, 422: {"model": Problem}}
)


class Question(BaseModel):
    document_id: str
    question: str


class Response(Answer):
    formula: str | None
    parsed: Parsed
    trace_id: str
    clarification: str | None = None
    cache_hit: bool


class Detail(Operand, Citation):
    footnotes: list[Footnote]
    company: str
    scope: str
    period_type: str
    period_start_date: date | None
    period_end_date: date | None
    reporting_basis: str
    restated: bool
    table_id: str | None
    row: int | None
    col: int | None
    extraction_method: str
    extraction_confidence: float


@router.get("/facts/{fact_id}")
def detail(fact_id: str, session_id: SessionID, db: DB) -> Detail:
    fact = db.scalar(
        select(Fact).join(Document).where(readable(session_id), Fact.fact_id == fact_id)
    )
    if not fact:
        raise UploadError(404, "not_found", "Fact not found.")
    doc = db.get(Document, fact.document_id)
    notes = links(fact.metric_raw, fact.pdf_page_index, doc.page_text or [])
    return Detail.model_validate(
        {**vars(fact), "value": str(fact.value), "footnotes": notes}
    )


class PlanCache:
    def __init__(self):
        self.entries = OrderedDict()
        self.lock = Lock()

    def get_plan(self, doc, question, rows, requester=None):
        # Include the resolution metadata to invalidate after re-extraction.
        index = tuple(
            (f.fact_id, f.company, f.metric_normalized, f.period, f.statement, f.scope)
            for f in rows
        )
        key = (
            requester or doc.session_hash,
            doc.document_id,
            doc.sha256,
            TAXONOMY_VERSION,
            PARSER_VERSION,
            configuration(),
            question.casefold(),
            doc.company,
            sha256(repr(index).encode()).digest(),
        )
        with self.lock:
            if key in self.entries:
                self.entries.move_to_end(key)
                parsed, plan, info = self.entries[key]
                return (
                    parsed,
                    plan,
                    {
                        **info,
                        "cache_hit": True,
                        "parser_ms": 0,
                        "tokens_in": 0,
                        "tokens_out": 0,
                    },
                )
        catalog = Catalog(
            tuple(
                sorted(
                    {f.metric_normalized for f in rows if f.metric_normalized in KNOWN}
                )
            ),
            tuple(
                sorted(
                    {f.period for f in rows if re.fullmatch(r"FY[0-9]{4}", f.period)},
                    reverse=True,
                )
            ),
        )
        parser = LLMParser()
        parsed = parser.parse(question, catalog)
        issuers = {row.company for row in rows if row.company}
        issuer = doc.company or (next(iter(issuers)) if len(issuers) == 1 else "")
        if (
            re.search(r"\bnet sales\b", normalize(question))
            and "net_sales_excluding_other_income" in catalog.metrics
        ):
            parsed = parsed.model_copy(
                update={
                    "metrics": [
                        "net_sales_excluding_other_income" if m == "revenue" else m
                        for m in parsed.metrics
                    ]
                }
            )
        plan = resolve(question, parsed, rows, issuer)
        with self.lock:
            self.entries[key] = (parsed, plan, parser.trace)
            if len(self.entries) > 256:
                self.entries.popitem(last=False)
        return parsed, plan, {**parser.trace, "cache_hit": False}


def lookup(fact):
    checks = verify_lookup(fact, pdf_source(fact.document_id))
    value = operand(fact)
    verified = all(c.passed for c in checks) and not isinstance(value, Failure)
    result = None
    answer = "Insufficient evidence. Review the cited cell and source PDF."
    if verified:
        result = Number(
            value=str(value.value),
            result_type=value.result_type,
            unit=value.unit,
            representation={
                "currency": "base_units",
                "percent": "percentage",
                "ratio": "fraction",
                "number": "number",
            }[value.result_type],
        )
        scale = {
            1000: "thousand",
            1000000: "million",
            10000000: "crore",
            1000000000: "billion",
        }.get(fact.scale)
        if scale and fact.fact_type in {"monetary", "count"}:
            answer = f"{fact.currency or ''} {fact.value:,f} {scale}".strip()
        elif fact.fact_type == "per_share":
            answer = f"{fact.currency} {fact.value:,f} per share"
        elif fact.fact_type == "percent":
            answer = f"{value.value}% (percentage)"
        else:
            answer = f"{value.value:,f} {value.unit}"
    return {
        "answer": answer,
        "result": result,
        "checks": checks,
        "status": "verified" if verified else "insufficient_evidence",
        "formula": None,
        "error": None,
        "operands": [Operand.model_validate({**vars(fact), "value": str(fact.value)})],
        "citations": [Citation.model_validate(fact, from_attributes=True)],
        "steps": [],
    }


def explain_outflow(answer, question, operation, facts):
    if (
        operation == "lookup"
        and len(facts) == 1
        and facts[0].statement == "cash_flow"
        and facts[0].value < 0
        and re.search(r"\bpositive\b", normalize(question))
    ):
        return answer.rstrip(".") + ". The negative sign records a cash outflow."
    return answer


def sentence(parsed, data, question, definition_note=None):
    years = [x["period"] if isinstance(x, dict) else x.period for x in data["operands"]]
    unique_years = list(dict.fromkeys(years))
    periods = " and ".join(unique_years)
    names = {
        "net_sales_excluding_other_income": "net sales",
        "eps_diluted": "diluted EPS",
        "eps_basic": "basic EPS",
    }
    labels = [names.get(m, m.replace("_", " ")) for m in parsed.metrics]
    label = labels[0]
    value = data["answer"]
    if parsed.operation == "multi_hop":
        fam = parsed.family or ""
        res = data["result"]
        if res["result_type"] == "currency":
            value = f"{Decimal(res['value']):,f} {res['unit']}"
        elif res["result_type"] == "ratio":
            value = res["value"]
        if fam == "margin_change":
            base_name = {
                "gross_profit": "gross margin",
                "operating_income": "operating margin",
                "net_income": "net margin",
            }.get(parsed.metrics[0], f"{labels[0]} margin")
            pct_val = f"{Decimal(res['value']):.2f} percentage points"
            p_hi, p_lo = sorted(unique_years, reverse=True)[:2]
            text = f"The change in {base_name} for {p_hi} compared with {p_lo} was {pct_val}."
        elif fam == "average_metric":
            text = f"Average {labels[0]} across {', '.join(unique_years)} was {value}."
        elif fam == "multi_year_total":
            text = f"Total {labels[0]} across {', '.join(unique_years)} was {value}."
        elif fam == "combined_opex":
            text = f"Combined R&D and SG&A expenses for {periods} were {value}."
        elif fam == "opex_share_of_revenue":
            text = f"Combined R&D and SG&A expenses relative to revenue for {periods} were {value}."
        elif fam == "net_debt":
            text = f"Net debt for {periods} was {value}."
        elif fam == "debt_to_equity":
            text = f"Debt-to-equity ratio for {periods} was {value}."
        elif fam == "quick_ratio":
            text = f"Quick ratio for {periods} was {value}."
        elif fam == "free_cash_flow":
            text = f"Free cash flow for {periods} was {value}."
        elif fam == "free_cash_flow_change":
            p_hi, p_lo = sorted(unique_years, reverse=True)[:2]
            text = f"The change in free cash flow for {p_hi} compared with {p_lo} was {value}."
        elif fam == "free_cash_flow_margin":
            text = f"Free cash flow margin for {periods} was {value}."
        elif fam == "free_cash_flow_ratio":
            text = f"Free cash flow to revenue ratio for {periods} was {value}."
        elif fam == "working_capital":
            text = f"Working capital for {periods} was {value}."
        elif fam == "working_capital_change":
            p_hi, p_lo = sorted(unique_years, reverse=True)[:2]
            text = f"The change in working capital for {p_hi} compared with {p_lo} was {value}."
        elif fam == "combined_component_ratio":
            text = f"The combined component share ({' + '.join(labels[:-1])} vs {labels[-1]}) for {periods} was {value}."
        else:
            text = f"The calculated result for {', '.join(labels)} ({periods}) was {value}."
        if definition_note:
            return f"{text} {definition_note.rstrip('.')}" + "."
        return text
    if parsed.operation == "margin":
        label = f"margin of {labels[0]} over {labels[1]}"
        if parsed.metrics[1] == "revenue":
            label = {
                "operating_income": "operating margin",
                "net_income": "net margin",
                "gross_profit": "gross margin",
            }.get(parsed.metrics[0], label)
    elif parsed.operation == "ratio":
        label = f"the ratio of {labels[0]} to {labels[1]}"
        value = data["result"]["value"]
    elif parsed.operation == "difference":
        label = (
            "the difference in " + labels[0]
            if len(labels) == 1
            else f"{labels[0]} minus {labels[1]}"
        )
        value = f"{Decimal(data['result']['value']):,f} {data['result']['unit']}"
    elif parsed.operation == "percent_change":
        label += " growth"
    elif parsed.operation == "cagr":
        label += " CAGR"
    prefix = (
        f"Using {max(years)}, the latest period in this filing, "
        if LATEST.search(normalize(question))
        else ""
    )
    if not prefix:
        label = label[0].upper() + label[1:]
    verb = (
        "were"
        if parsed.operation == "lookup"
        and label.endswith(("assets", "liabilities", "expenses"))
        else "was"
    )
    period_text = "" if prefix and len(years) == 1 else f" for {periods}"
    if parsed.operation in {"percent_change", "difference"} and len(set(years)) == 2:
        period_text = f" for {years[0]} compared with {years[1]}"
    return f"{prefix}{label}{period_text} {verb} {value}."


def clean(text):
    if len(text) > 500:
        raise UploadError(422, "question_too_long", "Use at most 500 characters.")
    text = "".join(
        " " if c.isspace() else c
        for c in text
        if c.isspace() or unicodedata.category(c) not in {"Cc", "Cf", "Cs"}
    )
    text = " ".join(text.split())
    if not text:
        raise UploadError(422, "empty_question", "Enter a question.")
    return text


@router.post("/ask", responses={409: {"model": Problem}})
def ask(body: Question, request: Request, session_id: SessionID, db: DB) -> Response:
    start = monotonic()
    doc = owned(body.document_id, session_id, db)
    question = clean(body.question)
    if doc.status != "ready":
        raise UploadError(409, "not_ready", "Wait for extraction to finish.")
    rows = list(
        db.scalars(
            select(Fact)
            .where(Fact.document_id == doc.document_id)
            .order_by(Fact.fact_id)
        )
    )
    parsed, plan, trace = request.app.state.plan_cache.get_plan(
        doc, question, rows, session_key(session_id)
    )
    match = (
        None
        if plan.clarification
        else question_check(question, doc.company, rows, plan.ids, plan.formula)
    )
    refusal = plan.clarification or (
        match.detail if match and not match.passed else None
    )
    if any(f.currency == "INR" for f in rows) and re.search(
        r"\b(?:usd|dollars?)\b", normalize(question)
    ):
        refusal = "The filing reports rupees. Currency conversion is unavailable."
    if not rows:
        refusal = "No readable primary statement figures were found. Upload a full text-based annual report. Scanned PDFs are unsupported."
    elif not doc.company:
        refusal = "Cannot identify the issuer. Upload the full report including its registration cover."
    if refusal:
        data = {
            "answer": refusal,
            "formula": None,
            "operands": [],
            "citations": [],
            "checks": [match] if match else [],
            "result": None,
            "error": None,
            "status": "insufficient_evidence",
            "steps": [],
        }
    elif plan.formula:
        data = run_program(
            Program(document_id=doc.document_id, program=plan.formula), doc, db
        ).model_dump()
    else:
        data = lookup(next(f for f in rows if f.fact_id == plan.ids[0]))
    if match and match.passed:
        # Preserve the existing check contract and the source/statement checks.
        for i, check in enumerate(data["checks"]):
            if isinstance(check, dict):
                check = Check(**check)
            if check.name == "scope" and check.passed:
                data["checks"][i] = Check(
                    "scope", True, f"{check.detail} {match.detail}"
                )
    if data["result"]:
        data["answer"] = explain_outflow(
            sentence(parsed, data, question, plan.definition_note),
            question,
            parsed.operation,
            [f for f in rows if f.fact_id in plan.ids],
        )
    response = Response(
        **data,
        parsed=parsed,
        trace_id=str(uuid4()),
        clarification=refusal,
        cache_hit=trace["cache_hit"],
    )
    trace.update(
        parsed=parsed.model_dump(),
        program=response.formula,
        status=response.status,
        latency_ms=int((monotonic() - start) * 1000),
    )
    db.add(
        QueryTrace(
            trace_id=response.trace_id,
            document_id=doc.document_id,
            question=question,
            result=trace,
        )
    )
    db.commit()
    return response
