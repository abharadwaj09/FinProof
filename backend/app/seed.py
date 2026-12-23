"""Read-only public filing. The colon cannot appear in browser session IDs."""

import sqlite3
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path

from sqlalchemy import and_, select, text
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


@contextmanager
def _exclusive(engine):
    # Hold a separate connection across the pipeline's short transactions.
    # A crash releases the lock, so only its successor can reclaim stale work.
    if engine.dialect.name == "postgresql":
        with engine.begin() as lock:
            lock.execute(
                text("SELECT pg_advisory_xact_lock(:key)"),
                {"key": int(DIGEST[:15], 16)},
            )
            yield
    else:
        # Lock a sidecar, leaving SQLite free for the pipeline's own writes.
        path = str(engine.url.database) + ".seed.db"
        with closing(sqlite3.connect(path, timeout=120)) as lock:
            lock.execute("BEGIN EXCLUSIVE")
            yield


def seed():
    check_file(REPORT)
    engine = make_engine()
    try:
        with _exclusive(engine):
            _ensure_demo(engine)
    finally:
        engine.dispose()


def _ensure_demo(engine):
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
            if doc.status in {"failed", "processing", "extracting"}:
                doc.progress = 0
                doc.status = "queued"
                doc.error = None
                db.commit()
        key = doc.document_id
        doc_status = doc.status
    if doc_status != "ready":
        process(engine, key, quiet=True)
    with Session(engine) as db:
        result = db.get(Document, key)
        if (
            result.status != "ready"
            or db.scalar(select(Fact.fact_id).filter_by(document_id=key).limit(1))
            is None
        ):
            raise RuntimeError("Demo indexing incomplete")


if __name__ == "__main__":
    seed()
    print("Apple filing ready.")
