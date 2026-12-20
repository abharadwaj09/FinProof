import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, event

load_dotenv(Path(__file__).resolve().parents[2] / ".env")


def database_url():
    return os.getenv("DATABASE_URL", "sqlite:///./finproof.db")


def make_engine():
    engine = create_engine(database_url())
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")

    return engine
