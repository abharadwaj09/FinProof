from threading import Event
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app import seed, startup_seed
from app.main import create_app
from app.models import Document, Fact


@pytest.mark.parametrize("value", [None, "false", "1"])
def test_disabled(database_target, monkeypatch, capsys, value):
    if value is None:
        monkeypatch.delenv("SEED_ON_START", raising=False)
    else:
        monkeypatch.setenv("SEED_ON_START", value)
    with TestClient(create_app()) as client:
        assert client.app.state.seed_worker is None
        assert client.get("/health").status_code == 200
    assert capsys.readouterr().out == ""


def test_health_during_seed_and_redacted_failure(database_target, monkeypatch, capsys):
    entered, release = Event(), Event()

    def fail():
        entered.set()
        release.wait(10)
        raise RuntimeError("sensitive provider details")

    monkeypatch.setenv("SEED_ON_START", "true")
    monkeypatch.setattr(startup_seed, "seed", fail)
    with TestClient(create_app()) as client:
        worker = client.app.state.seed_worker
        try:
            assert entered.wait(3)
            assert client.get("/health").json() == {"status": "ok"}
            assert worker.is_alive()
        finally:
            release.set()
            worker.join(5)
        assert client.get("/health").status_code == 200
    captured = capsys.readouterr()
    assert captured.out.splitlines() == ["demo seed started", "demo seed failed"]
    assert "sensitive" not in captured.err


def test_overlapping_starts_recover_interrupted_demo_once(client, monkeypatch, capsys):
    monkeypatch.setenv("MAX_UPLOAD_BYTES", str(seed.REPORT.stat().st_size))
    monkeypatch.setenv("SEED_ON_START", "true")
    engine = client.app.state.engine
    with seed.REPORT.open("rb") as source:
        doc = seed.register(engine, seed.OWNER, source, seed.REPORT.name, "Apple Inc.")
    with Session(engine) as db:
        db.get(Document, doc.document_id).status = "extracting"
        db.commit()
    entered, release = Event(), Event()
    calls = []
    process = seed.process

    def blocked(engine, key, **kwargs):
        calls.append(key)
        entered.set()
        assert release.wait(10)
        process(engine, key, **kwargs)

    monkeypatch.setattr(seed, "process", blocked)
    first = startup_seed.start_if_enabled()
    try:
        assert entered.wait(5)
        second = startup_seed.start_if_enabled()
        second.join(0.2)
        assert second.is_alive()
    finally:
        release.set()
    for worker in (first, second):
        worker.join(30)
        assert not worker.is_alive()
    assert calls == [doc.document_id]
    with Session(engine) as db:
        assert db.query(Document).one().status == "ready"
        assert db.query(Fact).count() > 0
    assert (
        capsys.readouterr().out.splitlines()
        == ["demo seed started"] * 2 + ["demo seed done"] * 2
    )


def test_postgres_lock_spans_work():
    engine = MagicMock()
    engine.dialect.name = "postgresql"
    transaction = engine.begin.return_value
    connection = transaction.__enter__.return_value
    with seed._exclusive(engine):
        sql, params = connection.execute.call_args.args
        assert str(sql) == "SELECT pg_advisory_xact_lock(:key)"
        assert 0 < params["key"] < 2**63
        transaction.__exit__.assert_not_called()
    transaction.__exit__.assert_called_once()
