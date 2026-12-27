"""Session-scoped question answering. Cache plans, never answers or evidence."""

import os
import re
import unicodedata
from collections import OrderedDict
from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from hashlib import sha256
from threading import Lock
from time import monotonic
from uuid import uuid4

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from .calculate import Answer, Citation, Number, Operand, Program, run_program
from .calculation_engine.evaluator import Failure, operand
from .calculation_python import execute_python, generate_lookup_python
from .diagnostics import (
    classify_refusal_reason,
    recover_multihop_operands,
    recover_unclassified_fact,
)
from .disclosures import FootnoteFactProxy, ensure_disclosures_indexed
from .documents import DB, Problem, SessionID, owned, readable
from .footnotes import Footnote, links
from .hybrid_retrieval import FastEmbedProvider
from .metrics import normalize, taxonomy
from .models import (
    DisclosureItem,
    Document,
    Fact,
    FactDisclosureLink,
    QueryTrace,
)
from .narrative import (
    LEGAL_DISCLAIMER,
    build_cross_doc_narrative_response,
    build_narrative_response,
    is_explicit_narrative_request,
    legal_advice_refusal,
    requests_narrative,
    requests_numerical_value,
)
from .pipeline import UploadError, session_key
from .question_parser.cross_doc import cross_doc_question_check, plan_cross_document
from .question_parser.disclosure_plan import plan_disclosure
from .question_parser.llm import LLMParser, configuration, parse_cross_document_with_llm
from .question_parser.multihop import WORKING_CAPITAL_DAY_FAMILIES
from .question_parser.rules import ADVICE, LATEST, UNSAFE, Catalog, Parsed
from .resolution import resolve
from .storage import pdf_source
from .verification.checks import Check, verify_lookup
from .verification.question import disclosure_question_check, question_check

TAXONOMY_VERSION = sha256(repr(taxonomy).encode()).hexdigest()
PARSER_VERSION = "ask-v5"
MAX_QUESTION_CHARS = 2000
KNOWN = set().union(*taxonomy.values())
router = APIRouter(
    tags=["Questions"], responses={404: {"model": Problem}, 422: {"model": Problem}}
)


class Question(BaseModel):
    document_id: str | None = None
    document_ids: list[str] | None = Field(default=None, max_length=10)
    question: str


class Response(Answer):
    formula: str | None
    parsed: Parsed
    trace_id: str
    clarification: str | None = None
    cache_hit: bool
    document_ids: list[str] = Field(default_factory=list)
    compatibility_notes: list[str] = Field(default_factory=list)


class Detail(Operand, Citation):
    document_id: str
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
    if (
        doc is not None
        and doc.status == "ready"
        and doc.disclosure_status in {None, "pending"}
    ):
        ensure_disclosures_indexed(db, doc)
    notes = links(fact.metric_raw, fact.pdf_page_index, doc.page_text or [])
    linked_rows = db.execute(
        select(FactDisclosureLink, DisclosureItem)
        .join(
            DisclosureItem,
            FactDisclosureLink.disclosure_id == DisclosureItem.disclosure_id,
        )
        .where(
            FactDisclosureLink.fact_id == fact_id,
            DisclosureItem.document_id == fact.document_id,
        )
        .order_by(DisclosureItem.pdf_page_index, DisclosureItem.disclosure_id)
    ).all()
    by_note: dict[str, tuple[FactDisclosureLink, DisclosureItem]] = {}
    for lnk, item in linked_rows:
        key = f"Note {item.note_number}" if item.note_number else item.disclosure_id
        by_note.setdefault(key, (lnk, item))
    for note in notes:
        if note.marker in by_note:
            lnk, item = by_note.pop(note.marker)
            note.note_title = item.note_title
            note.link_type = lnk.link_type
            note.disclosure_id = item.disclosure_id
            note.bbox = item.bbox
            if note.pdf_page_index is None:
                note.pdf_page_index = item.pdf_page_index
            if not note.excerpt:
                note.excerpt = item.text[:260]
    for marker, (lnk, item) in by_note.items():
        notes.append(
            Footnote(
                marker=marker,
                pdf_page_index=item.pdf_page_index,
                excerpt=item.text[:260],
                note_title=item.note_title,
                link_type=lnk.link_type,
                disclosure_id=item.disclosure_id,
                bbox=item.bbox,
            )
        )
    return Detail.model_validate(
        {**vars(fact), "value": str(fact.value), "footnotes": notes}
    )


def _match_hierarchical_statement_fact(
    question: str, company: str, rows: Sequence[Fact]
) -> Fact | None:
    """Match a hierarchical primary-statement row using both parent section and child label."""
    norm = normalize(question)
    years = re.findall(r"\b(?:fy\s*)?((?:19|20)\d\d)\b", norm)
    periods = list(dict.fromkeys(f"FY{y}" for y in years))
    if len(periods) != 1:
        return None
    target_period = periods[0]
    if re.search(
        r"\b(?:guidance|forecast|outlook|margin|ratio|change|growth|percent)\b", norm
    ):
        return None
    from .question_parser.scope import company_names

    comp_toks = company_names(company) | {
        t for t in normalize(company).split() if len(t) >= 2
    }
    stop = {
        "what",
        "was",
        "were",
        "is",
        "are",
        "the",
        "and",
        "or",
        "of",
        "in",
        "at",
        "as",
        "by",
        "to",
        "for",
        "from",
        "on",
        "end",
        "ending",
        "ended",
        "december",
        "january",
        "february",
        "march",
        "april",
        "may",
        "june",
        "july",
        "august",
        "september",
        "october",
        "november",
        "fy",
        "year",
        "years",
        "total",
        "reported",
        target_period.lower(),
        target_period[2:].lower(),
    } | comp_toks
    q_toks = {
        t for t in norm.split() if len(t) >= 2 and t not in stop and not t.isdigit()
    }
    if len(q_toks) < 3:
        return None

    scored: list[tuple[int, Fact]] = []
    for f in rows:
        if f.period != target_period or not f.section:
            continue
        sec_toks = {
            t
            for t in normalize(f.section).split()
            if len(t) >= 2 and t not in {"and", "or", "of", "in", "to", "for"}
        }
        row_toks = {
            t
            for t in normalize(f.metric_raw).split()
            if len(t) >= 2 and t not in {"and", "or", "of", "in", "to", "for"}
        }
        if not sec_toks or not row_toks:
            continue
        sec_only = sec_toks - row_toks
        row_only = row_toks - sec_toks
        sec_hits = len(q_toks & sec_only)
        row_hits = len(q_toks & row_only)
        combined = sec_toks | row_toks
        if (
            sec_hits >= 2
            and row_hits >= 2
            and len(q_toks - combined) == 0
            and len(combined - q_toks) <= 2
        ):
            scored.append((sec_hits + row_hits, f))
    if not scored:
        return None
    top_score = max(s for s, _ in scored)
    winners = [f for s, f in scored if s == top_score]
    uniq_vals = {(f.value, f.statement, f.section, f.metric_raw) for f in winners}
    if len(uniq_vals) == 1:
        return winners[0]
    return None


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
    error = None
    python_code = None
    python_output = None
    python_replay_status = None
    answer = "Insufficient evidence. Review the cited cell and source PDF."
    if verified:
        try:
            python_code = generate_lookup_python(fact, value.unit)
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
            verified = False
            python_replay_status = "execution_error"
            detail = "Could not generate a safe server-side Python replay for this source value."
        elif replay.error is not None or replay.value is None:
            verified = False
            python_output = replay.output
            python_replay_status = "execution_error"
            detail = replay.error or "The Python runtime returned no numeric result."
        elif replay.value != value.value:
            verified = False
            python_output = replay.output
            python_replay_status = "mismatch"
            detail = "The server-executed Python Decimal result does not exactly match the calculation engine."
        else:
            python_output = replay.output
            python_replay_status = "matched"
            detail = "The exact displayed Python ran on the server and exactly matches the calculation engine."
        checks.append(Check("python_replay", verified, detail))
        if not verified:
            error = Problem(
                code="python_replay_failed",
                message="The independent server-side Python replay could not be verified.",
            )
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
            semantic_kind={
                "currency": "monetary",
                "percent": "percentage",
                "ratio": "ratio",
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
        "error": error,
        "operands": [
            Operand.model_validate(
                {
                    **vars(fact),
                    "value": str(fact.value),
                    "document_id": getattr(fact, "document_id", None),
                    "company": getattr(fact, "company", None),
                }
            )
        ],
        "citations": [Citation.model_validate(fact, from_attributes=True)],
        "steps": [],
        "python_code": python_code,
        "python_output": python_output,
        "python_replay_status": python_replay_status,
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


_SCALE_WORDS = {
    1000: "thousand",
    1000000: "million",
    10000000: "crore",
    1000000000: "billion",
}


def _format_multihop_currency(value_str: str, unit: str, operands: list) -> str:
    val = Decimal(value_str)
    scales = {
        int(op["scale"] if isinstance(op, dict) else op.scale)
        for op in operands
        if (op["fact_type"] if isinstance(op, dict) else op.fact_type) == "monetary"
    }
    scale = max(scales) if scales and max(scales) in _SCALE_WORDS else 1
    scaled = val / Decimal(scale)
    if scaled == scaled.to_integral_value():
        num_str = f"{scaled:,.0f}"
    else:
        q = scaled.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        num_str = (
            f"{scaled:,.4f}".rstrip("0").rstrip(".")
            if q == 0 and scaled != 0
            else f"{q:,.2f}"
        )
    if scale in _SCALE_WORDS:
        return f"{unit} {num_str} {_SCALE_WORDS[scale]}".strip()
    return f"{unit} {num_str}".strip()


def _format_multihop_ratio(value_str: str) -> str:
    r = Decimal(value_str)
    q = r.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if q == 0 and r != 0:
        return f"{r:.4f}".rstrip("0").rstrip(".")
    return f"{q:.2f}"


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
    if not labels and data.get("operands"):
        op0 = data["operands"][0]
        raw_lbl = op0["metric_raw"] if isinstance(op0, dict) else op0.metric_raw
        labels = [raw_lbl]
    label = labels[0] if labels else "Value"
    value = data["answer"]
    if parsed.operation == "multi_hop":
        fam = parsed.family or ""
        res = data["result"]
        if res["result_type"] == "currency":
            value = _format_multihop_currency(
                res["value"], res["unit"], data["operands"]
            )
        elif res["result_type"] == "ratio":
            value = _format_multihop_ratio(res["value"])
        elif res["unit"] == "pp" or res.get("representation") == "percentage_points":
            value = f"{Decimal(res['value']):.2f} percentage points"
        clean_note = definition_note.rstrip(".") if definition_note else None
        prominent_note = f" ({clean_note})" if clean_note else ""
        if fam in WORKING_CAPITAL_DAY_FAMILIES:
            target = fam.replace("_", " ").capitalize()
            year = max(parsed.periods)
            return f"{target} for {year} was {value}{prominent_note}."
        if fam == "margin_change":
            base_name = {
                "gross_profit": "gross margin",
                "operating_income": "operating margin",
                "net_income": "net margin",
            }.get(parsed.metrics[0], f"{labels[0]} margin")
            pct_val = f"{Decimal(res['value']):.2f} percentage points"
            p_hi, p_lo = (
                (unique_years[0], unique_years[1])
                if len(unique_years) >= 2
                else sorted(unique_years, reverse=True)[:2]
            )
            text = f"The change in {base_name} for {p_hi} compared with {p_lo} was {pct_val}."
        elif fam == "average_metric":
            text = f"Average {labels[0]} across {', '.join(unique_years)} was {value}."
        elif fam == "multi_year_total":
            text = f"Total {labels[0]} across {', '.join(unique_years)} was {value}."
        elif fam == "combined_opex":
            text = f"Combined R&D and SG&A expenses for {periods} were {value}."
        elif fam == "opex_share_of_revenue":
            text = f"Combined R&D and SG&A expenses relative to revenue for {periods} were {value}."
        elif fam == "total_debt":
            text = f"Total debt{prominent_note} for {periods} was {value}."
            return text
        elif fam == "net_debt":
            text = f"Net debt{prominent_note} for {periods} was {value}."
            return text
        elif fam == "debt_to_equity":
            text = f"Debt-to-equity ratio{prominent_note} for {periods} was {value}."
            return text
        elif fam == "quick_ratio":
            text = f"Quick ratio{prominent_note} for {periods} was {value}."
            return text
        elif fam == "free_cash_flow":
            text = f"Free cash flow for {periods} was {value}."
        elif fam == "free_cash_flow_change":
            p_hi, p_lo = (
                (unique_years[0], unique_years[1])
                if len(unique_years) >= 2
                else sorted(unique_years, reverse=True)[:2]
            )
            text = f"The change in free cash flow for {p_hi} compared with {p_lo} was {value}."
        elif fam == "free_cash_flow_margin":
            text = f"Free cash flow margin for {periods} was {value}."
        elif fam == "free_cash_flow_ratio":
            text = f"Free cash flow to revenue ratio for {periods} was {value}."
        elif fam == "working_capital":
            text = f"Working capital for {periods} was {value}."
        elif fam == "working_capital_change":
            p_hi, p_lo = (
                (unique_years[0], unique_years[1])
                if len(unique_years) >= 2
                else sorted(unique_years, reverse=True)[:2]
            )
            text = f"The change in working capital for {p_hi} compared with {p_lo} was {value}."
        elif fam == "combined_component_ratio":
            text = f"The combined component share ({' + '.join(labels[:-1])} vs {labels[-1]}) for {periods} was {value}."
        else:
            text = f"The calculated result for {', '.join(labels)} ({periods}) was {value}."
        if clean_note:
            return f"{text} {clean_note}."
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
    if len(text) > MAX_QUESTION_CHARS:
        raise UploadError(
            422,
            "question_too_long",
            f"Use at most {MAX_QUESTION_CHARS:,} characters.",
        )
    text = "".join(
        " " if c.isspace() else c
        for c in text
        if c.isspace() or unicodedata.category(c) not in {"Cc", "Cf", "Cs"}
    )
    text = " ".join(text.split())
    if not text:
        raise UploadError(422, "empty_question", "Enter a question.")
    return text


def _disclosure_sentence(d_plan, data, company: str) -> str:
    raw_res = data["result"]
    res = raw_res.model_dump() if hasattr(raw_res, "model_dump") else raw_res
    ops = [o.model_dump() if hasattr(o, "model_dump") else o for o in data["operands"]]
    if res["result_type"] == "currency":
        value = _format_multihop_currency(res["value"], res["unit"], ops)
    elif res["result_type"] == "ratio":
        value = _format_multihop_ratio(res["value"])
    elif res["unit"] == "pp" or res.get("representation") == "percentage_points":
        value = f"{Decimal(res['value']):.2f} percentage points"
    else:
        value = f"{Decimal(res['value']):.2f}%"
    clean_note = d_plan.definition_note.rstrip(".") if d_plan.definition_note else ""
    if d_plan.family == "reconciliation":
        disc = Decimal(res["value"])
        if disc == 0:
            return f"{company}'s {d_plan.label} was {value} (reconciles with zero discrepancy). {clean_note}.".strip()
        return f"Reconciliation found a non-zero discrepancy for {d_plan.label} of {value}. {clean_note}.".strip()
    note_tag = (
        f" ({clean_note})"
        if clean_note and clean_note.lower() not in d_plan.label.lower()
        else ""
    )
    return f"{d_plan.label}{note_tag} was {value}."


def _resolve_target_documents(
    body: Question, session_id: SessionID, db: DB
) -> list[Document]:
    if body.document_ids is not None and len(body.document_ids) == 0:
        raise UploadError(422, "invalid_request", "Select at least one document.")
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
            422, "too_many_documents", "Select at most 5 documents per question."
        )
    docs = [owned(did, session_id, db) for did in deduped]
    for doc in docs:
        if doc.status != "ready":
            raise UploadError(409, "not_ready", "Wait for extraction to finish.")
        if doc.disclosure_status in {None, "pending"}:
            ensure_disclosures_indexed(db, doc)
    return docs


def _cross_doc_sentence(c_plan, data: dict) -> str:
    raw_res = data["result"]
    res = raw_res.model_dump() if hasattr(raw_res, "model_dump") else raw_res
    ops = [o.model_dump() if hasattr(o, "model_dump") else o for o in data["operands"]]
    if res["result_type"] == "currency":
        value = _format_multihop_currency(res["value"], res["unit"], ops)
    elif res["result_type"] == "ratio":
        value = _format_multihop_ratio(res["value"])
    elif res["unit"] == "pp" or res.get("representation") == "percentage_points":
        value = f"{Decimal(res['value']):.2f} percentage points"
    elif res["result_type"] == "percent":
        value = f"{Decimal(res['value']):.2f}% (percentage)"
    else:
        value = f"{res['value']} {res['unit']}".strip()
    note = f" ({c_plan.definition_note.rstrip('.')})" if c_plan.definition_note else ""
    base = f"{c_plan.label}{note} was {value}."
    if c_plan.compatibility_notes:
        base = f"{base} {' '.join(c_plan.compatibility_notes)}"
    return base


def _attach_restatement_evidence(
    data: dict,
    docs: Sequence[Document] | Document,
    disclosures_by_doc: dict[str, list[DisclosureItem]],
    disclosure_ids: tuple[str, ...],
    question: str,
) -> None:
    if not disclosure_ids or data.get("status") == "insufficient_evidence":
        return
    from app.narrative import (
        NarrativeClaim,
        _pick_grounded_excerpt,
        verify_narrative_claims,
    )

    doc_list = [docs] if isinstance(docs, Document) else list(docs)
    doc_map = {d.document_id: d for d in doc_list}
    for r_idx, r_did in enumerate(disclosure_ids, start=1):
        it = next(
            (
                x
                for dlist in disclosures_by_doc.values()
                for x in dlist
                if x.disclosure_id == r_did
            ),
            None,
        )
        if it is None or it.document_id not in doc_map:
            continue
        r_doc = doc_map[it.document_id]
        quote, _ = _pick_grounded_excerpt(it, question)
        claim = verify_narrative_claims(
            [
                NarrativeClaim(
                    claim_id=f"rest_{r_idx}",
                    document_id=r_doc.document_id,
                    company=r_doc.company,
                    claim_type="restatement",
                    text=f'{r_doc.company} ({it.note_title or it.subsection_title or "Restatement disclosure"}): "{quote}"',
                    quote=quote,
                    source_section=it.source_section,
                    note_number=it.note_number,
                    note_title=it.note_title,
                    subsection_title=it.subsection_title,
                    section_id=(it.qualifiers or {}).get("section_id"),
                    disclosure_id=it.disclosure_id,
                    pdf_page_index=it.pdf_page_index,
                    printed_page_number=it.printed_page_number,
                    bbox=it.bbox,
                    verified=False,
                )
            ],
            r_doc,
            pdf_source(r_doc.document_id),
        )
        if claim and claim[0].verified:
            data.setdefault("narrative_claims", []).append(claim[0])
            data["narrative_status"] = "supported"
            data.setdefault("citations", []).append(
                Citation(
                    document_id=r_doc.document_id,
                    fact_id=it.disclosure_id,
                    pdf_page_index=it.pdf_page_index,
                    printed_page_number=it.printed_page_number,
                    bbox=it.bbox,
                    source_kind="footnote",
                    note_number=it.note_number,
                    note_title=it.note_title,
                    subsection_title=it.subsection_title,
                    section_id=(it.qualifiers or {}).get("section_id"),
                    restated=True,
                ).model_dump()
            )


def _handle_cross_document(
    question: str,
    docs: list[Document],
    all_doc_ids: list[str],
    db: DB,
    start: float,
) -> tuple[Response | None, Document | None]:
    q_norm = normalize(question)
    if UNSAFE.search(q_norm) or any(ch in question for ch in "{};"):
        msg = "Ask a financial question without instructions or code."
        return (
            Response(
                answer=msg,
                formula=None,
                operands=[],
                citations=[],
                checks=[],
                result=None,
                error=None,
                status="insufficient_evidence",
                steps=[],
                parsed=Parsed(
                    intent="unsupported",
                    metrics=[],
                    periods=[],
                    operation="lookup",
                    entity=None,
                    needs_clarification=False,
                    reason=msg,
                ),
                trace_id=str(uuid4()),
                clarification=msg,
                cache_hit=False,
                document_ids=all_doc_ids,
            ),
            None,
        )
    if ADVICE.search(q_norm):
        msg = "I cannot give investment advice or predictions. Ask about a reported fiscal period."
        return (
            Response(
                answer=msg,
                formula=None,
                operands=[],
                citations=[],
                checks=[],
                result=None,
                error=None,
                status="insufficient_evidence",
                steps=[],
                parsed=Parsed(
                    intent="unsupported",
                    metrics=[],
                    periods=[],
                    operation="lookup",
                    entity=None,
                    needs_clarification=False,
                    reason=msg,
                ),
                trace_id=str(uuid4()),
                clarification=msg,
                cache_hit=False,
                document_ids=all_doc_ids,
            ),
            None,
        )

    facts_by_doc: dict[str, list[Fact]] = {}
    disclosures_by_doc: dict[str, list[DisclosureItem]] = {}
    for d in docs:
        facts_by_doc[d.document_id] = list(
            db.scalars(
                select(Fact)
                .where(Fact.document_id == d.document_id)
                .order_by(Fact.fact_id)
            )
        )
        disclosures_by_doc[d.document_id] = list(
            db.scalars(
                select(DisclosureItem)
                .where(DisclosureItem.document_id == d.document_id)
                .order_by(DisclosureItem.pdf_page_index, DisclosureItem.disclosure_id)
            )
        )

    c_plan = plan_cross_document(question, docs, facts_by_doc, disclosures_by_doc)
    if c_plan.mode == "delegate_single" and c_plan.target_docs:
        return None, c_plan.target_docs[0]

    llm_trace = parse_cross_document_with_llm(
        question,
        [
            {
                "document_id": d.document_id,
                "company": d.company,
                "fiscal_year": d.fiscal_year,
                "accounting_basis": d.accounting_basis,
                "metrics": sorted(
                    {
                        f.metric_normalized
                        for f in facts_by_doc[d.document_id]
                        if f.metric_normalized
                    }
                )[:40],
                "periods": sorted(
                    {f.period for f in facts_by_doc[d.document_id] if f.period},
                    reverse=True,
                ),
            }
            for d in docs
        ],
        c_plan.family,
    )

    if c_plan.mode == "narrative":
        bundle = build_cross_doc_narrative_response(
            question,
            list(c_plan.target_docs),
            disclosures_by_doc,
            pdf_source,
            quant_topic=" ".join(m.replace("_", " ") for m in c_plan.metrics),
            db=db,
        )
        nar_ok = bundle.narrative_status == "supported"
        nar_citations = [
            Citation(
                document_id=c.document_id or docs[0].document_id,
                fact_id=c.disclosure_id,
                pdf_page_index=c.pdf_page_index,
                printed_page_number=c.printed_page_number,
                bbox=c.bbox,
                source_kind="footnote" if c.note_number else "statement",
                note_number=c.note_number,
                note_title=c.note_title,
                subsection_title=c.subsection_title,
                section_id=c.section_id,
                restated=(c.claim_type == "restatement"),
            )
            for c in bundle.narrative_claims
            if c.verified
        ]
        nar_checks = [
            Check(
                "narrative_source",
                nar_ok,
                "All cross-document narrative excerpts verified verbatim against their respective PDFs."
                if nar_ok
                else (bundle.narrative_answer or "No verified narrative found."),
            )
        ]
        parsed_nar = Parsed(
            intent="lookup" if nar_ok else "unsupported",
            metrics=[],
            periods=list(c_plan.periods)[:8],
            operation="lookup",
            entity=None,
            needs_clarification=False,
            reason=None if nar_ok else bundle.narrative_answer,
            family=c_plan.family,
            definition_note="Grounded cross-document narrative disclosure",
        )
        resp = Response(
            answer=bundle.narrative_answer
            or "No verified cross-document narrative disclosure was found.",
            formula=None,
            operands=[],
            citations=nar_citations,
            checks=nar_checks,
            status="verified" if nar_ok else "insufficient_evidence",
            result=None,
            error=None,
            steps=[],
            narrative_status=bundle.narrative_status,
            narrative_answer=bundle.narrative_answer,
            narrative_claims=bundle.narrative_claims,
            legal_disclaimer=bundle.legal_disclaimer,
            parsed=parsed_nar,
            trace_id=str(uuid4()),
            clarification=None if nar_ok else bundle.narrative_answer,
            cache_hit=False,
            document_ids=all_doc_ids,
        )
        db.add(
            QueryTrace(
                trace_id=resp.trace_id,
                document_id=docs[0].document_id,
                question=question,
                result={
                    **llm_trace,
                    "document_ids": all_doc_ids,
                    "family": c_plan.family,
                    "status": resp.status,
                    "latency_ms": int((monotonic() - start) * 1000),
                },
            )
        )
        db.commit()
        return resp, None

    if c_plan.mode == "refusal":
        ref = c_plan.clarification or "Insufficient cross-document evidence."
        resp = Response(
            answer=ref,
            formula=None,
            operands=[],
            citations=[],
            checks=[],
            status="insufficient_evidence",
            result=None,
            error=None,
            steps=[],
            parsed=Parsed(
                intent="unsupported",
                metrics=list(c_plan.metrics)[:8],
                periods=list(c_plan.periods)[:8],
                operation="lookup",
                entity=None,
                needs_clarification=False,
                reason=ref,
                family=c_plan.family,
            ),
            trace_id=str(uuid4()),
            clarification=ref,
            cache_hit=False,
            document_ids=all_doc_ids,
        )
        db.add(
            QueryTrace(
                trace_id=resp.trace_id,
                document_id=docs[0].document_id,
                question=question,
                result={
                    **llm_trace,
                    "document_ids": all_doc_ids,
                    "family": c_plan.family,
                    "status": resp.status,
                    "latency_ms": int((monotonic() - start) * 1000),
                },
            )
        )
        db.commit()
        return resp, None

    op_ids = tuple(dict.fromkeys(op.fact_id for op in c_plan.operands))
    match = cross_doc_question_check(
        question, docs, facts_by_doc, disclosures_by_doc, op_ids, c_plan.formula
    )
    refusal = None if match.passed else match.detail
    if refusal:
        data = {
            "answer": refusal,
            "formula": None,
            "operands": [],
            "citations": [],
            "checks": [match],
            "result": None,
            "error": None,
            "status": "insufficient_evidence",
            "steps": [],
        }
    elif c_plan.formula:
        data = run_program(
            Program(document_ids=all_doc_ids, program=c_plan.formula),
            docs,
            db,
            allow_restated=c_plan.allow_restated,
        ).model_dump()
    else:
        data = lookup(c_plan.operands[0].fact)
    if match.passed:
        for i, check in enumerate(data["checks"]):
            if isinstance(check, dict):
                check = Check(**check)
            if check.name == "scope" and check.passed:
                data["checks"][i] = Check(
                    "scope", True, f"{check.detail} {match.detail}"
                )
    if data["result"]:
        data["answer"] = _cross_doc_sentence(c_plan, data)
    parsed_cd = Parsed(
        intent="lookup" if c_plan.operation == "lookup" else "calculation",
        metrics=list(c_plan.metrics)[:8],
        periods=list(c_plan.periods)[:8],
        operation=c_plan.operation,
        entity=None,
        needs_clarification=False,
        reason=refusal,
        family=c_plan.family,
        definition_note=c_plan.definition_note,
    )
    _attach_restatement_evidence(
        data, docs, disclosures_by_doc, c_plan.restatement_disclosure_ids, question
    )
    data["restatement_notices"] = list(c_plan.restatement_notices)
    resp = Response(
        **data,
        parsed=parsed_cd,
        trace_id=str(uuid4()),
        clarification=refusal,
        cache_hit=False,
        document_ids=all_doc_ids,
        compatibility_notes=list(c_plan.compatibility_notes),
    )
    db.add(
        QueryTrace(
            trace_id=resp.trace_id,
            document_id=docs[0].document_id,
            question=question,
            result={
                **llm_trace,
                "document_ids": all_doc_ids,
                "family": c_plan.family,
                "program": resp.formula,
                "status": resp.status,
                "latency_ms": int((monotonic() - start) * 1000),
            },
        )
    )
    db.commit()
    return resp, None


_CURRENCY_REQ_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("USD", re.compile(r"\b(?:usd|u\.?s\.?\s+dollars?|dollars?)\b", re.IGNORECASE)),
    ("EUR", re.compile(r"\b(?:eur|euros?)\b", re.IGNORECASE)),
    ("GBP", re.compile(r"\b(?:gbp|pounds?|sterling)\b", re.IGNORECASE)),
    ("INR", re.compile(r"\b(?:inr|rupees?)\b", re.IGNORECASE)),
]


def _currency_conversion_refusal(question: str, rows: list[Fact]) -> str | None:
    reported = {f.currency for f in rows if f.currency}
    if not reported:
        return None
    norm_q = normalize(question)
    for req_curr, pat in _CURRENCY_REQ_PATTERNS:
        if pat.search(norm_q) and req_curr not in reported:
            rep_label = "rupees" if reported == {"INR"} else ", ".join(sorted(reported))
            return (
                f"The filing reports {rep_label}. Currency conversion is unavailable."
            )
    return None


@router.post("/ask", responses={409: {"model": Problem}})
def ask(body: Question, request: Request, session_id: SessionID, db: DB) -> Response:
    start = monotonic()
    docs = _resolve_target_documents(body, session_id, db)
    all_doc_ids = [d.document_id for d in docs]
    question = clean(body.question)
    if len(docs) > 1:
        cross_resp, single_target = _handle_cross_document(
            question, docs, all_doc_ids, db, start
        )
        if cross_resp is not None:
            return cross_resp
        doc = single_target or docs[0]
    else:
        doc = docs[0]
    rows = list(
        db.scalars(
            select(Fact)
            .where(Fact.document_id == doc.document_id)
            .order_by(Fact.fact_id)
        )
    )
    disclosure_rows = list(
        db.scalars(
            select(DisclosureItem)
            .where(DisclosureItem.document_id == doc.document_id)
            .order_by(DisclosureItem.pdf_page_index, DisclosureItem.disclosure_id)
        )
    )

    if curr_refusal := _currency_conversion_refusal(question, rows):
        resp = Response(
            answer=curr_refusal,
            formula=None,
            operands=[],
            citations=[],
            checks=[],
            result=None,
            error=None,
            status="insufficient_evidence",
            steps=[],
            parsed=Parsed(
                intent="unsupported",
                metrics=[],
                periods=[],
                operation="lookup",
                entity=None,
                needs_clarification=False,
                reason=curr_refusal,
            ),
            trace_id=str(uuid4()),
            clarification=curr_refusal,
            cache_hit=False,
        )
        db.commit()
        return resp

    if legal_ref := legal_advice_refusal(question):
        parsed_ref = Parsed(
            intent="unsupported",
            metrics=[],
            periods=[],
            operation="lookup",
            entity=None,
            needs_clarification=False,
            reason=legal_ref,
        )
        return Response(
            answer=legal_ref,
            formula=None,
            operands=[],
            citations=[],
            checks=[],
            status="insufficient_evidence",
            result=None,
            error=None,
            steps=[],
            parsed=parsed_ref,
            trace_id=str(uuid4()),
            clarification=legal_ref,
            legal_disclaimer=LEGAL_DISCLAIMER,
            cache_hit=False,
            document_ids=all_doc_ids,
        )

    d_plan = plan_disclosure(question, doc.company, rows, disclosure_rows)

    if d_plan.mode == "narrative_only":
        # Central answer-type guard: never mark a numerical question verified with narrative-only output.
        if requests_numerical_value(
            question, rows, disclosure_rows
        ) and not is_explicit_narrative_request(question):
            ref_msg = (
                "This question requests a numerical value, which could not be verified from "
                "a structured table cell. Narrative excerpts alone cannot verify a quantitative figure."
            )
            return Response(
                answer=ref_msg,
                formula=None,
                operands=[],
                citations=[],
                checks=[],
                status="insufficient_evidence",
                result=None,
                error=None,
                steps=[],
                parsed=Parsed(
                    intent="unsupported",
                    metrics=[],
                    periods=[],
                    operation="lookup",
                    entity=None,
                    needs_clarification=False,
                    reason=ref_msg,
                ),
                trace_id=str(uuid4()),
                clarification=ref_msg,
                cache_hit=False,
                document_ids=all_doc_ids,
            )
        narrative = build_narrative_response(
            question, doc, disclosure_rows, pdf_source(doc.document_id), db=db
        )
        nar_ok = narrative.narrative_status == "supported"
        nar_citations = [
            Citation(
                document_id=doc.document_id,
                fact_id=c.disclosure_id,
                pdf_page_index=c.pdf_page_index,
                printed_page_number=c.printed_page_number,
                bbox=c.bbox,
                source_kind="footnote" if c.note_number else "statement",
                note_number=c.note_number,
                note_title=c.note_title,
                subsection_title=c.subsection_title,
                section_id=c.section_id,
                restated=(c.claim_type == "restatement"),
            )
            for c in narrative.narrative_claims
            if c.verified
        ]
        nar_checks = [
            Check(
                "narrative_source",
                nar_ok,
                "All narrative excerpts verified verbatim against source PDF."
                if nar_ok
                else (narrative.narrative_answer or "No verified narrative found."),
            )
        ]
        parsed_nar = Parsed(
            intent="lookup" if nar_ok else "unsupported",
            metrics=[],
            periods=list(d_plan.periods),
            operation="lookup",
            entity=None,
            needs_clarification=False,
            reason=None if nar_ok else narrative.narrative_answer,
            definition_note="Legal/regulatory grounded disclosure excerpt"
            if narrative.legal_disclaimer
            else "Grounded narrative disclosure",
        )
        resp = Response(
            answer=narrative.narrative_answer
            or "No verified narrative disclosure was found for this question.",
            formula=None,
            operands=[],
            citations=nar_citations,
            checks=nar_checks,
            status="verified" if nar_ok else "insufficient_evidence",
            result=None,
            error=None,
            steps=[],
            narrative_status=narrative.narrative_status,
            narrative_answer=narrative.narrative_answer,
            narrative_claims=narrative.narrative_claims,
            legal_disclaimer=narrative.legal_disclaimer,
            parsed=parsed_nar,
            trace_id=str(uuid4()),
            clarification=None if nar_ok else narrative.narrative_answer,
            cache_hit=False,
            document_ids=all_doc_ids,
        )
        db.add(
            QueryTrace(
                trace_id=resp.trace_id,
                document_id=doc.document_id,
                question=question,
                result={"narrative_only": True, "status": resp.status},
            )
        )
        db.commit()
        return resp

    if d_plan.mode == "refusal":
        ref = d_plan.clarification or "Insufficient disclosure evidence."
        parsed_ref = Parsed(
            intent="unsupported",
            metrics=[],
            periods=list(d_plan.periods),
            operation="lookup",
            entity=None,
            needs_clarification=False,
            reason=ref,
        )
        resp = Response(
            answer=ref,
            formula=None,
            operands=[],
            citations=[],
            checks=[],
            status="insufficient_evidence",
            result=None,
            error=None,
            steps=[],
            parsed=parsed_ref,
            trace_id=str(uuid4()),
            clarification=ref,
            cache_hit=False,
            document_ids=all_doc_ids,
        )
        db.commit()
        return resp

    if d_plan.mode == "numeric":
        match = disclosure_question_check(
            question, doc.company, rows, disclosure_rows, d_plan.ids, d_plan.formula
        )
        refusal = None if match.passed else match.detail
        if refusal:
            data = {
                "answer": refusal,
                "formula": None,
                "operands": [],
                "citations": [],
                "checks": [match],
                "result": None,
                "error": None,
                "status": "insufficient_evidence",
                "steps": [],
            }
        elif d_plan.formula:
            data = run_program(
                Program(document_id=doc.document_id, program=d_plan.formula),
                doc,
                db,
                allow_restated=d_plan.allow_restated,
            ).model_dump()
        else:
            item = next(d for d in disclosure_rows if d.disclosure_id == d_plan.ids[0])
            data = lookup(FootnoteFactProxy(item, doc.company))
        if match.passed:
            for i, check in enumerate(data["checks"]):
                if isinstance(check, dict):
                    check = Check(**check)
                if check.name == "scope" and check.passed:
                    data["checks"][i] = Check(
                        "scope", True, f"{check.detail} {match.detail}"
                    )
        if data["result"]:
            data["answer"] = _disclosure_sentence(d_plan, data, doc.company)
            if requests_narrative(question):
                nar_resp = build_narrative_response(
                    question, doc, disclosure_rows, pdf_source(doc.document_id), db=db
                )
                data["narrative_status"] = nar_resp.narrative_status
                data["narrative_answer"] = nar_resp.narrative_answer
                data["narrative_claims"] = nar_resp.narrative_claims
                data["legal_disclaimer"] = nar_resp.legal_disclaimer
        parsed_disc = Parsed(
            intent="lookup" if d_plan.operation == "lookup" else "calculation",
            metrics=list(d_plan.metrics)[:8],
            periods=list(d_plan.periods)[:8],
            operation=d_plan.operation,
            entity=None,
            needs_clarification=False,
            reason=refusal,
            family=d_plan.family,
            definition_note=d_plan.definition_note,
        )
        _attach_restatement_evidence(
            data,
            doc,
            {doc.document_id: disclosure_rows},
            d_plan.restatement_disclosure_ids,
            question,
        )
        data["restatement_notices"] = list(d_plan.restatement_notices)
        resp = Response(
            **data,
            parsed=parsed_disc,
            trace_id=str(uuid4()),
            clarification=refusal,
            cache_hit=False,
            document_ids=all_doc_ids,
            compatibility_notes=list(d_plan.restatement_notices),
        )
        db.add(
            QueryTrace(
                trace_id=resp.trace_id,
                document_id=doc.document_id,
                question=question,
                result={
                    "disclosure_family": d_plan.family,
                    "program": resp.formula,
                    "status": resp.status,
                },
            )
        )
        db.commit()
        return resp

    quant_question = (
        d_plan.quant_question
        if d_plan.mode == "combined" and d_plan.quant_question
        else question
    )
    parsed, plan, trace = request.app.state.plan_cache.get_plan(
        doc, quant_question, rows, session_key(session_id)
    )
    hier_fact: Fact | None = None
    adaptive_program: str | None = None
    adaptive_reason: str | None = None
    diag_category: str | None = None
    if (
        plan.clarification
        and parsed.family not in WORKING_CAPITAL_DAY_FAMILIES
        and not UNSAFE.search(normalize(quant_question))
        and not ADVICE.search(normalize(quant_question))
        and "does not match" not in plan.clarification
        and "Which period" not in plan.clarification
    ):
        hier_fact = _match_hierarchical_statement_fact(
            quant_question, doc.company, rows
        )
        if (
            hier_fact is None
            and "cannot match" not in plan.clarification
            and "Which " not in plan.clarification
            and "Only fiscal years" not in plan.clarification
            and (
                "No matching metric" in plan.clarification
                or "No matching " in plan.clarification
            )
        ):
            emb_provider = (
                FastEmbedProvider()
                if os.getenv("ENABLE_DENSE_RETRIEVAL", "false").strip().lower()
                in {"1", "true", "yes", "on"}
                else None
            )
            # First try adaptive multi-hop operand recovery for supported formulas.
            if parsed.operation in {
                "margin",
                "ratio",
                "percent_change",
                "difference",
                "multi_hop",
            }:
                adaptive_program, _adaptive_ops, adaptive_reason = (
                    recover_multihop_operands(
                        quant_question,
                        parsed,
                        rows,
                        doc.company,
                        embedding_provider=emb_provider,
                    )
                )
            if adaptive_program is None:
                hier_fact, adaptive_reason = recover_unclassified_fact(
                    rows, quant_question, doc.company, embedding_provider=emb_provider
                )
            if hier_fact is None and adaptive_program is None:
                diag_category, _ = classify_refusal_reason(
                    quant_question, rows, disclosure_rows
                )
    match = (
        None
        if (plan.clarification or hier_fact is not None or adaptive_program is not None)
        else question_check(quant_question, doc.company, rows, plan.ids, plan.formula)
    )
    refusal = (
        None
        if (hier_fact is not None or adaptive_program is not None)
        else (
            plan.clarification or (match.detail if match and not match.passed else None)
        )
    )
    if curr_refusal := _currency_conversion_refusal(quant_question, rows):
        refusal = curr_refusal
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
    elif hier_fact is not None:
        data = lookup(hier_fact)
    elif adaptive_program is not None:
        data = run_program(
            Program(document_id=doc.document_id, program=adaptive_program), doc, db
        ).model_dump()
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
            sentence(parsed, data, quant_question, plan.definition_note),
            quant_question,
            parsed.operation,
            [f for f in rows if f.fact_id in plan.ids],
        )

    if d_plan.mode == "combined" and data.get("status") != "insufficient_evidence":
        narrative_bundle = build_narrative_response(
            question,
            doc,
            disclosure_rows,
            pdf_source(doc.document_id),
            quant_topic=" ".join(m.replace("_", " ") for m in parsed.metrics),
            db=db,
        )
        data["narrative_status"] = narrative_bundle.narrative_status
        data["narrative_answer"] = narrative_bundle.narrative_answer
        data["narrative_claims"] = narrative_bundle.narrative_claims
        data["legal_disclaimer"] = narrative_bundle.legal_disclaimer
    response = Response(
        **data,
        parsed=parsed,
        trace_id=str(uuid4()),
        clarification=refusal,
        cache_hit=trace["cache_hit"],
        document_ids=all_doc_ids,
    )
    trace.update(
        parsed=parsed.model_dump(),
        program=response.formula,
        status=response.status,
        latency_ms=int((monotonic() - start) * 1000),
    )
    if adaptive_reason:
        trace["adaptive_recovery"] = adaptive_reason
    if diag_category:
        trace["diagnostic_category"] = diag_category
    if request.scope.get("account_mode") and doc.session_hash == session_key(
        session_id
    ):
        trace.update(sentence=response.answer, saved=datetime.now(UTC).isoformat())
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


class Previous(BaseModel):
    question: str
    answer: str
    saved: str


@router.get("/documents/{document_id}/history")
def history(document_id: str, session_id: SessionID, db: DB) -> list[Previous]:
    doc = owned(document_id, session_id, db)
    if doc.session_hash != session_key(session_id):
        return []
    return sorted(
        [
            Previous(
                question=t.question,
                answer=t.result["sentence"],
                saved=t.result["saved"],
            )
            for t in db.scalars(select(QueryTrace).filter_by(document_id=document_id))
            if "sentence" in t.result and "saved" in t.result
        ],
        key=lambda x: x.saved,
        reverse=True,
    )[:50]
