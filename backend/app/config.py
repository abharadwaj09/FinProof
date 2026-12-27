import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import create_engine, event

load_dotenv(Path(__file__).resolve().parents[2] / ".env")


def database_url():
    url = os.getenv("DATABASE_URL", "sqlite:///./finproof.db")
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def make_engine():
    engine = create_engine(database_url(), pool_pre_ping=True, hide_parameters=True)
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")

    return engine


def upload_dir() -> Path:
    return Path(os.getenv("UPLOAD_DIR", "./uploads")).resolve()


def max_upload_bytes() -> int:
    limit = int(os.getenv("MAX_UPLOAD_BYTES", "26214400"))
    if limit <= 0:
        raise ValueError("MAX_UPLOAD_BYTES must be positive")
    return min(limit, 25 * 1024 * 1024)


def max_pdf_pages() -> int:
    limit = int(os.getenv("MAX_PDF_PAGES", "1000"))
    if limit <= 0:
        raise ValueError("MAX_PDF_PAGES must be positive")
    return min(limit, 1000)


def calculation_depth() -> int:
    depth = int(os.getenv("CALCULATION_MAX_DEPTH", "12"))
    if not 1 <= depth <= 64:
        raise ValueError("CALCULATION_MAX_DEPTH must be between 1 and 64")
    return depth
