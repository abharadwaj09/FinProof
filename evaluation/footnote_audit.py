"""Run from the repository root with PYTHONPATH=backend."""

from pathlib import Path

import pymupdf
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.extraction import index_statements
from app.footnotes import links
from app.models import Base, Document, Fact


def audit(path):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db, pymupdf.open(path) as pdf:
        db.add(Document(document_id="audit", filename=path.name, company=""))
        db.commit()
        pages = [page.get_text() for page in pdf]
        index_statements(engine, "audit", pdf, pages)
        rows = db.execute(
            select(Fact.pdf_page_index, Fact.row, Fact.metric_raw)
            .distinct()
            .order_by(Fact.pdf_page_index, Fact.row)
        )
        found = linked = 0
        for index, _, label in rows:
            for note in links(label, index, pages):
                found += 1
                page = note.pdf_page_index
                linked += int(page is not None)
                print(
                    index + 1,
                    label,
                    note.marker,
                    "→",
                    page + 1 if page is not None else "unresolved",
                    (note.excerpt or "").split("\n")[0],
                )
        print(path.name, "found", found, "linked", linked)


if __name__ == "__main__":
    for name in ("apple-10k", "jnj-2024", "exxonmobil-2024", "infosys-2025"):
        audit(Path("datasets/reports") / f"{name}.pdf")
