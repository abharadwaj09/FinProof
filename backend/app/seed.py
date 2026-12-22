"""Read-only public filing. The colon cannot appear in browser session IDs."""

from hashlib import sha256
from pathlib import Path

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from .config import make_engine
from .models import Document, Fact
from .pipeline import process, register, session_key
from .storage import pdf_source, storage_backend

REPORT = Path(__file__).resolve().parents[2] / "datasets/reports/apple-10k.pdf"
DIGEST = "44f722a4508a2c162104187fb8c83b47678acf1628ebe8606520c4659be6ad2d"
OWNER = "system:apple"


def identity():
    return and_(Document.session_hash == session_key(OWNER), Document.sha256 == DIGEST)


def published():
    return and_(identity(), Document.status == "ready")


def check_file(path):
    if sha256(path.read_bytes()).hexdigest() != DIGEST:
        raise ValueError("Unexpected demo filing")


def seed():
    check_file(REPORT)
    engine = make_engine()
    try:
        with Session(engine) as db:
            doc = db.scalar(select(Document).where(identity()))
            if doc is None:
                with REPORT.open("rb") as source:
                    doc = register(engine, OWNER, source, REPORT.name, "Apple Inc.")
            else:
                try:
                    with pdf_source(doc.document_id) as path:
                        check_file(path)
                except FileNotFoundError:
                    storage_backend().put(doc.document_id, REPORT)
                if doc.status == "failed":
                    doc.status = "queued"
                    doc.error = None
                    db.commit()
            key = doc.document_id
        process(engine, key)
        with Session(engine) as db:
            result = db.get(Document, key)
            if (
                result.status != "ready"
                or db.scalar(select(Fact.fact_id).filter_by(document_id=key).limit(1))
                is None
            ):
                raise RuntimeError("Demo indexing incomplete")
    finally:
        engine.dispose()


if __name__ == "__main__":
    seed()
    print("Apple filing ready.")
