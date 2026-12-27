"""Session-scoped evidence inspection. Never turn retrieval scores into verified claims."""

import re
from decimal import Decimal, localcontext

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from .calculate import Citation, Program, run_program
from .disclosures import Disclosure, disclosures
from .documents import DB, SessionID, owned
from .models import Fact
from .pipeline import UploadError
from .retrieval import rank
from .statements import Cell, make_cell
from .storage import pdf_source
from .verification.checks import read_sources

router = APIRouter(tags=["Research"])


class Selection(BaseModel):
    document_id: str
    fact_id: str


class Research(BaseModel):
    selections: list[Selection] = Field(min_length=1, max_length=2)
    query: str = Field(default="", max_length=180)


class Passage(BaseModel):
    pdf_page_index: int
    text: str


_SECTION_HEADINGS = (
    (
        "Revenue Recognition",
        re.compile(
            r"(?im)^\s*(?:revenue recognition(?: policy)?|recognition of revenue)\s*$"
        ),
    ),
    (
        "Accounting Policies",
        re.compile(
            r"(?im)^\s*(?:summary of significant accounting policies|accounting policies)\s*$"
        ),
    ),
    (
        "Legal Proceedings",
        re.compile(r"(?im)^\s*(?:legal proceedings|item 3\.? legal proceedings)\s*$"),
    ),
    (
        "Income Taxes",
        re.compile(r"(?im)^\s*(?:income taxes|income tax audit|tax audits?)\s*$"),
    ),
    (
        "Risk Factors",
        re.compile(r"(?im)^\s*(?:risk factors|item 1a\.? risk factors)\s*$"),
    ),
)


def _section_heading_at(page: str, offset: int) -> str | None:
    prefix = page[:offset]
    matches = [
        (match.start(), label)
        for label, pattern in _SECTION_HEADINGS
        for match in pattern.finditer(prefix)
    ]
    return max(matches, default=(-1, None))[1]


class Step(BaseModel):
    label: str
    answer: str
    inputs: list[str]
    citations: list[Citation]


class Report(BaseModel):
    company: str
    filename: str
    cell: Cell
    notes: list[Disclosure]
    passages: list[Passage]
    steps: list[Step]
    restated: bool
    year_end: str | None


class Findings(BaseModel):
    reports: list[Report]
    difference: str | None = None
    caution: str | None = None


def search(pages, query):
    if not query.strip():
        return []
    chunks = []
    headings = []
    for index, page in enumerate(pages):
        for start in range(0, len(page), 600):
            text = page[start : start + 720].strip()
            if text:
                chunks.append(Passage(pdf_page_index=index, text=text))
                headings.append(_section_heading_at(page, start + len(text)))
            if len(chunks) >= 5000:
                break
        if len(chunks) >= 5000:
            break
    indices = rank(
        query,
        [p.text for p in chunks],
        headings=headings,
    )
    return [chunks[i] for i in indices]


def steps(doc, fact, db):
    if (
        fact.statement != "income"
        or fact.metric_normalized != "revenue"
        or fact.value <= 0
    ):
        return []

    def unique(metric):
        rows = list(
            db.scalars(
                select(Fact).filter_by(
                    document_id=doc.document_id,
                    statement="income",
                    metric_normalized=metric,
                    period=fact.period,
                )
            )
        )
        return rows[0] if len(rows) == 1 else None

    cost = unique("cost_of_revenue")
    gross = unique("gross_profit")
    if not cost or not gross or cost.value < 0:
        return []
    if any(
        (
            f.scope,
            f.reporting_basis,
            f.restated,
            f.period_end_date,
            f.currency,
            f.fact_type,
        )
        != (
            fact.scope,
            fact.reporting_basis,
            fact.restated,
            fact.period_end_date,
            fact.currency,
            fact.fact_type,
        )
        for f in (cost, gross)
    ):
        return []
    addition = f"add({gross.fact_id},{cost.fact_id})"
    result = []
    for label, formula, inputs in [
        (
            "Gross profit plus cost of revenue equals reported revenue",
            addition,
            [gross.raw_text, cost.raw_text],
        ),
        (
            "Gross profit divided by reconciled revenue",
            f"margin({gross.fact_id},{addition})",
            [gross.raw_text, fact.raw_text],
        ),
    ]:
        verified = run_program(
            Program(document_id=doc.document_id, program=formula), doc, db
        )
        if verified.status != "verified":
            return []
        if (
            formula == addition
            and Decimal(verified.result.value) != fact.value * fact.scale
        ):
            return []
        result.append(
            Step(
                label=label,
                answer=verified.answer.removesuffix(" (percentage)"),
                inputs=inputs,
                citations=[
                    Citation.model_validate(f, from_attributes=True)
                    for f in ((gross, cost) if formula == addition else (gross, fact))
                ],
            )
        )
    return result


def difference(a, b):
    if not a.metric_normalized or a.metric_normalized != b.metric_normalized:
        return None, "Select the same mapped metric."
    if a.document_id == b.document_id:
        return None, "Select two different filings."
    if (
        a.fact_type != "monetary"
        or b.fact_type != "monetary"
        or not a.currency
        or a.currency != b.currency
    ):
        return None, "Only monetary amounts in the same currency can be compared."
    for field in (
        "statement",
        "section",
        "scope",
        "reporting_basis",
        "restated",
        "period_type",
        "period",
        "period_start_date",
        "period_end_date",
    ):
        if getattr(a, field) != getattr(b, field):
            return (
                None,
                "Periods, accounting basis, scope or statements differ. Review both sources.",
            )
    if not a.period_end_date:
        return None, "Year-end dates are unavailable."
    with localcontext() as ctx:
        ctx.prec = 64
        delta = a.value * a.scale - b.value * b.scale
    return f"{delta:,f} {a.currency}", None


@router.post("/research")
def research(body: Research, session_id: SessionID, db: DB) -> Findings:
    reports = []
    rows = []
    for selection in body.selections:
        doc = owned(selection.document_id, session_id, db)
        fact = db.scalar(
            select(Fact).filter_by(
                document_id=doc.document_id, fact_id=selection.fact_id
            )
        )
        if not fact:
            raise UploadError(404, "not_found", "Fact not found in this filing.")
        if doc.status != "ready" or not doc.company:
            raise UploadError(
                409, "not_ready", "Choose a ready filing with a known issuer."
            )
        cell = make_cell(fact, read_sources(pdf_source(doc.document_id), [fact]))
        if not cell.verified:
            raise UploadError(
                409,
                "unverified",
                "The statement cell could not be verified. Check its PDF.",
            )
        rows.append(fact)
        pages = doc.page_text or []
        reports.append(
            Report(
                company=doc.company,
                filename=doc.filename,
                cell=cell,
                notes=disclosures(fact, pages),
                passages=search(pages, body.query),
                steps=steps(doc, fact, db),
                restated=fact.restated,
                year_end=str(fact.period_end_date) if fact.period_end_date else None,
            )
        )
    delta, warning = difference(*rows) if len(rows) == 2 else (None, None)
    return Findings(reports=reports, difference=delta, caution=warning)
