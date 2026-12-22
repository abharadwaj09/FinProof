from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import event

from app import config
from app.main import create_app


def pytest_addoption(parser):
    parser.addoption(
        "--postgres",
        action="store_true",
        help="Use isolated PostgreSQL schemas via DATABASE_URL",
    )


@pytest.fixture
def database_target(request, tmp_path, monkeypatch):
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "uploads"))
    (tmp_path / "uploads").mkdir()
    monkeypatch.setenv("MAX_UPLOAD_BYTES", "1048576")
    if not request.config.getoption("--postgres"):
        monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path}/test.db")
        yield
        return

    if not config.database_url().startswith("postgresql+psycopg://"):
        pytest.fail("--postgres requires a PostgreSQL DATABASE_URL")
    schema = "test_" + uuid4().hex
    admin = config.make_engine()
    create_engine = config.create_engine

    def isolated_engine(*args, **kwargs):
        engine = create_engine(*args, **kwargs)

        @event.listens_for(engine, "connect", insert=True)
        def isolate(dbapi, _):
            # No public fallback, including during Alembic introspection.
            dbapi.execute(f"SET search_path TO {schema}")
            dbapi.commit()

        return engine

    with admin.begin() as conn:
        conn.exec_driver_sql(f"CREATE SCHEMA {schema}")
    monkeypatch.setattr(config, "create_engine", isolated_engine)
    try:
        yield
    finally:
        with admin.begin() as conn:
            conn.exec_driver_sql(f"DROP SCHEMA {schema} CASCADE")
        admin.dispose()


@pytest.fixture
def client(database_target):
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "head")
    with TestClient(create_app()) as client:
        yield client
    command.downgrade(cfg, "base")
