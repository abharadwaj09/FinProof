from pathlib import Path

from sqlalchemy.orm import Session

from .config import make_engine
from .models import Document
from .pipeline import UploadError, process, register

REPORT = Path(__file__).resolve().parents[2] / "datasets/reports/apple-10k.pdf"


def seed():
    engine = make_engine()
    try:
        with REPORT.open("rb") as source:
            try:
                doc = register(engine, "demo", source, REPORT.name, "Apple Inc.")
            except UploadError as exc:
                if exc.code != "duplicate":
                    raise
                print("Apple filing already registered in session demo.")
                return
        process(engine, doc.document_id)
        with Session(engine) as db:
            result = db.get(Document, doc.document_id)
            if result.status != "ready":
                raise RuntimeError(result.error)
            print(
                f"{result.filename}: {result.page_count} pages, {result.status} (X-Session-Id: demo)"
            )
    finally:
        engine.dispose()


if __name__ == "__main__":
    seed()
