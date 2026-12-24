"""Optional document-backed queue. Run one or more python -m app.jobs workers."""

import os
import sqlite3
from contextlib import closing, contextmanager
from time import sleep

from sqlalchemy import select, text, update

from .config import make_engine
from .models import Document
from .pipeline import process
from .seed import identity


def enabled():
    return os.getenv("DURABLE_PROCESSING", "").lower() == "true"


@contextmanager
def claim(engine):
    # One processor per database. An OS or transaction lock releases on process death.
    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            yield conn.scalar(
                text("SELECT pg_try_advisory_xact_lock(:lock)"),
                {"lock": 0x4650524F4F464A},
            )
    else:
        with closing(
            sqlite3.connect(str(engine.url.database) + ".jobs.db", timeout=0)
        ) as lock:
            try:
                lock.execute("BEGIN EXCLUSIVE")
            except sqlite3.OperationalError:
                yield False
            else:
                yield True


def work_once(engine):
    if not enabled():
        raise RuntimeError(
            "Enable durable processing on all API and worker hosts first."
        )
    with claim(engine) as acquired:
        if not acquired:
            return False
        with engine.begin() as db:
            key = db.scalar(
                select(Document.document_id)
                .where(
                    ~identity(),
                    Document.status.in_(("queued", "processing", "extracting")),
                )
                .order_by(Document.document_id)
                .limit(1)
            )
            if not key:
                return False
            db.execute(
                update(Document)
                .where(Document.document_id == key)
                .values(status="queued", progress=0, error=None)
            )
        process(engine, key, quiet=True)
        return True


if __name__ == "__main__":
    if not enabled():
        raise SystemExit("Set DURABLE_PROCESSING=true before starting the worker.")
    engine = make_engine()
    while True:
        try:
            if not work_once(engine):
                sleep(2)
        except Exception:  # noqa: BLE001
            print("Document worker unavailable", flush=True)
            sleep(10)
