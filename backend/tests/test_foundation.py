from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Document, Fact, FactRelation, QueryTrace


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
        if client.app.state.engine.dialect.name == "postgresql":
            prove_anon_is_denied(client.app.state.engine)
        fact.pdf_page_index = -1
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()
        fact.document_id = "missing"
        with pytest.raises(IntegrityError):
            db.flush()


def prove_anon_is_denied(engine):
    from app.models import Base

    tables = sorted([*Base.metadata.tables, "alembic_version"])
    # All tables have rows from test_models. Grant ordinary read privileges
    # in a rolled-back transaction so only RLS can account for zero rows.
    with engine.connect() as conn:
        schema = conn.scalar(text("SELECT current_schema()"))
        assert schema.startswith("test_")
        conn.exec_driver_sql(f"GRANT USAGE ON SCHEMA {schema} TO anon")
        for table in tables:
            assert conn.scalar(text(f"SELECT count(*) FROM {table}")) > 0
            assert not conn.scalar(
                text(
                    "SELECT count(*) FROM pg_policies WHERE schemaname=current_schema() AND tablename=:name"
                ),
                {"name": table},
            )
            conn.exec_driver_sql(f"GRANT SELECT ON {table} TO anon")
        conn.exec_driver_sql("SET LOCAL ROLE anon")
        assert conn.scalar(text("SELECT current_user")) == "anon"
        for table in tables:
            assert conn.scalar(
                text("SELECT row_security_active(:name)"), {"name": table}
            )
            assert conn.scalar(text(f"SELECT count(*) FROM {table}")) == 0
            print(f"{table}: RLS active, no policies, anon sees 0 rows")


def test_migration_roundtrip(database_target):
    from alembic import command
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from sqlalchemy import inspect

    from app.config import make_engine

    cfg = Config("alembic.ini")
    revisions = list(reversed(list(ScriptDirectory.from_config(cfg).walk_revisions())))
    engine = make_engine()
    try:
        for revision in revisions:
            command.upgrade(cfg, revision.revision)
            with engine.connect() as conn:
                assert (
                    conn.scalar(text("SELECT version_num FROM alembic_version"))
                    == revision.revision
                )
            print(engine.dialect.name, "up", revision.revision)
        for revision in reversed(revisions):
            command.downgrade(cfg, revision.down_revision or "base")
            with engine.connect() as conn:
                assert (
                    conn.scalar(text("SELECT version_num FROM alembic_version"))
                    == revision.down_revision
                )
            print(engine.dialect.name, "down", revision.revision)
        assert set(inspect(engine).get_table_names()) == {"alembic_version"}
    finally:
        engine.dispose()
