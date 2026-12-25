"""Statement rows in filing order, with reusable verified calculation inputs."""

from decimal import Decimal
from itertools import groupby
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import distinct, select

from .calculate import Citation, Operand
from .documents import DB, Owned, Problem
from .models import Fact
from .pipeline import UploadError
from .storage import pdf_source
from .verification.checks import Check, Sources, read_sources, verify_lookup

router = APIRouter(tags=["Statements"])


class Cell(Operand, Citation):
    document_id: str
    display: str
    checks: list[Check]
    verified: bool
    usd_millions: str | None


class Line(BaseModel):
    row: int | None
    label: str
    metric: str | None
    cells: list[Cell]
    change_program: str | None
    unavailable: Literal["Not presented", "n/a", "Insufficient evidence"] | None


class Section(BaseModel):
    name: str | None
    rows: list[Line]


class Statement(BaseModel):
    statement: str | None
    sections: list[Section]


class Statements(BaseModel):
    periods: list[str]
    statements: list[Statement]
    margins: dict[str, str]


def make_cell(f: Fact, sources: Sources) -> Cell:
    checks = verify_lookup(f, pdf_source(f.document_id), sources)
    verified = all(c.passed for c in checks)
    display = f.raw_text
    if f.fact_type == "per_share" and display.strip() not in {"—", "–", "-"}:
        amount = f"{abs(f.value):,.2f}"
        display = f"({amount})" if f.value < 0 else amount
    millions = None
    if verified and f.currency == "USD" and f.fact_type == "monetary":
        millions = format(f.value * f.scale / Decimal(1000000), "f")
    return Cell.model_validate(
        {
            **vars(f),
            "value": str(f.value),
            "display": display,
            "checks": checks,
            "verified": verified,
            "usd_millions": millions,
        }
    )


def change(facts, periods):
    if len(periods) < 2:
        return None, "Not presented"
    pair = [[f for f in facts if f.period == year] for year in periods[:2]]
    if not all(pair):
        return None, "Not presented"
    if any(len(matches) != 1 for matches in pair):
        return None, "Insufficient evidence"
    new, old = (matches[0] for matches in pair)
    if not new.metric_normalized or old.metric_normalized != new.metric_normalized:
        return None, "Insufficient evidence"
    if old.value == 0 or old.value < 0 < new.value:
        return None, "n/a"
    return f"percent_change({new.fact_id},{old.fact_id})", None


def margin_programs(rows, periods):
    programs = {}
    for year in periods:
        pair = [
            [
                f
                for f in rows
                if f.statement == "income"
                and f.period == year
                and f.metric_normalized == metric
            ]
            for metric in ("operating_income", "revenue")
        ]
        if all(len(group) == 1 for group in pair):
            programs[year] = f"margin({pair[0][0].fact_id},{pair[1][0].fact_id})"
    return programs


@router.get(
    "/documents/{document_id}/facts",
    responses={code: {"model": Problem} for code in (404, 409, 422)},
)
def facts(
    doc: Owned,
    db: DB,
    statement: Literal["income", "balance", "cash_flow"] | None = None,
    metric: str | None = None,
    period: str | None = None,
    mapped_only: bool = False,
) -> Statements:
    if doc.status != "ready":
        raise UploadError(409, "not_ready", "Wait for extraction to finish.")
    owned = Fact.document_id == doc.document_id
    periods = list(
        db.scalars(
            select(distinct(Fact.period)).where(owned).order_by(Fact.period.desc())
        )
    )
    query = select(Fact).where(owned)
    if statement is not None:
        query = query.where(Fact.statement == statement)
    if metric is not None:
        query = query.where(Fact.metric_normalized == metric)
    if period is not None:
        query = query.where(Fact.period == period)
        periods = [period] if period in periods else []
    if mapped_only:
        query = query.where(Fact.metric_normalized.is_not(None))
    rows = list(db.scalars(query.order_by(Fact.pdf_page_index, Fact.row, Fact.col)))
    sources = read_sources(pdf_source(doc.document_id), rows)
    statements = []
    for kind, group in groupby(rows, key=lambda f: f.statement):
        sections = []
        for name, items in groupby(group, key=lambda f: f.section):
            lines = []
            for _, values in groupby(
                items, key=lambda f: (f.pdf_page_index, f.table_id, f.row, f.metric_raw)
            ):
                cells = list(values)
                first = cells[0]
                program, reason = change(cells, periods)
                lines.append(
                    Line(
                        row=first.row,
                        label=first.metric_raw,
                        metric=first.metric_normalized,
                        cells=[make_cell(f, sources) for f in cells],
                        change_program=program,
                        unavailable=reason,
                    )
                )
            sections.append(Section(name=name, rows=lines))
        statements.append(Statement(statement=kind, sections=sections))
    return Statements(
        periods=periods, statements=statements, margins=margin_programs(rows, periods)
    )
