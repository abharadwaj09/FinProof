from datetime import date
from decimal import Decimal

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.main import create_app
from app.models import Document, Fact, FactRelation, QueryTrace


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/test.db")
    config = Config("alembic.ini")
    command.upgrade(config, "head")
    with TestClient(create_app()) as client:
        yield client
    command.downgrade(config, "base")


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_models(client):
    amount = "12345678901234567890.012300"
    with Session(client.app.state.engine) as db:
        doc = Document(filename="report.pdf", company="Example")
        db.add(doc)
        db.flush()
        for key in ("a", "b"):
            db.add(
                Fact(
                    fact_id=key,
                    document_id=doc.document_id,
                    company=doc.company,
                    metric_raw="Net sales",
                    metric_normalized="revenue",
                    value=Decimal(amount),
                    raw_text=amount,
                    scale=1,
                    currency="USD",
                    fact_type="monetary",
                    period="FY24",
                    period_type="duration",
                    period_start_date=date(2024, 1, 1),
                    period_end_date=date(2024, 12, 31),
                    scope="consolidated",
                    reporting_basis="GAAP",
                    pdf_page_index=0,
                    bbox=[1, 2, 3, 4],
                    extraction_method="text",
                    extraction_confidence=1,
                )
            )
        db.flush()
        db.add(FactRelation(source_id="a", target_id="b", relation="duplicate"))
        db.add(QueryTrace(question="Sales?", result={"operands": ["a"]}))
        db.commit()
        assert db.scalar(text("SELECT value FROM facts LIMIT 1")) == amount
        fact = db.get(Fact, "a")
        assert fact.value == Decimal(amount)
        assert fact.printed_page_number is None and not fact.restated
        assert fact.bbox == [1, 2, 3, 4]
        assert db.query(FactRelation).one().target_id == "b"
        assert db.query(QueryTrace).one().result == {"operands": ["a"]}
        fact.pdf_page_index = -1
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()
        fact.document_id = "missing"
        with pytest.raises(IntegrityError):
            db.flush()
