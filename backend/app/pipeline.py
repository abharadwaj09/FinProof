"""Validate before acceptance, then index the PDF in a fresh transaction."""

import hashlib
import logging
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from typing import BinaryIO
from uuid import uuid4

import pymupdf
from sqlalchemy import Engine, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .config import max_pdf_pages, max_upload_bytes, upload_dir
from .extraction import index_statements
from .models import Document
from .storage import pdf_path, pdf_source, storage_backend

__all__ = [
    "UploadError",
    "pdf_path",
    "process",
    "register",
    "session_key",
    "upload_dir",
]

# MuPDF does not support concurrent calls from multiple threads.
_pdf_lock = Lock()
logger = logging.getLogger(__name__)


class UploadError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code


def session_key(session_id: str) -> str:
    return hashlib.sha256(session_id.encode()).hexdigest()


def safe_name(filename: str) -> str:
    leaf = filename.replace("\\", "/").split("/")[-1]
    stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", Path(leaf).stem).strip("_-")[:120]
    return (stem or "report") + ".pdf"


def write_pdf(source: BinaryIO, path: Path) -> str:
    limit = max_upload_bytes()
    digest = hashlib.sha256()
    total = 0
    with path.open("xb") as output:
        while chunk := source.read(min(65536, limit + 1 - total)):
            total += len(chunk)
            if total > limit:
                raise UploadError(
                    413, "too_large", f"Upload a PDF of at most {limit} bytes."
                )
            if not output.tell() and not chunk.startswith(b"%PDF-"):
                raise UploadError(415, "not_pdf", "Choose a PDF file.")
            digest.update(chunk)
            output.write(chunk)
    if not total:
        raise UploadError(422, "empty", "The file is empty. Choose a PDF with content.")
    return digest.hexdigest()


def validate_pdf(path: Path) -> int:
    # Read bounded upload bytes from memory so a failing open/repair in MuPDF
    # cannot hold an OS file lock on TemporaryDirectory cleanup on Windows.
    data = path.read_bytes()
    try:
        with _pdf_lock, pymupdf.open(stream=data, filetype="pdf") as pdf:
            if pdf.needs_pass:
                raise UploadError(
                    422, "password_protected", "Remove the PDF password and try again."
                )
            if not pdf.is_pdf or pdf.is_repaired:
                raise ValueError("Invalid PDF structure")
            page_limit = max_pdf_pages()
            if pdf.page_count > page_limit:
                raise UploadError(
                    413,
                    "too_many_pages",
                    f"Upload a PDF with at most {page_limit} pages.",
                )
            characters = 0
            has_content = False
            for page in pdf:
                characters += sum(c.isalnum() for c in page.get_text())
                has_content |= bool(page.get_contents())
                if characters >= 10 * pdf.page_count:
                    return pdf.page_count
            if not has_content:
                raise UploadError(
                    422, "empty", "The PDF has no content. Choose a populated PDF."
                )
            raise UploadError(422, "scanned", "scanned PDFs are not supported yet")
    except (RuntimeError, ValueError, pymupdf.FileDataError) as exc:
        raise UploadError(
            422, "corrupted", "The PDF is corrupted. Export it again and retry."
        ) from exc


def register(
    engine: Engine, session_id: str, source: BinaryIO, filename: str, company: str
) -> Document:
    doc = Document(
        document_id=str(uuid4()),
        session_hash=session_key(session_id),
        filename=safe_name(filename),
        company=company,
    )
    storage = storage_backend()
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "incoming.pdf"
        doc.sha256 = write_pdf(source, path)
        doc.page_count = validate_pdf(path)
        with Session(engine, expire_on_commit=False) as db:
            db.add(doc)
            try:
                db.flush()
            except IntegrityError as exc:
                db.rollback()
                if (
                    db.query(Document)
                    .filter_by(session_hash=doc.session_hash, sha256=doc.sha256)
                    .first()
                ):
                    raise UploadError(
                        409, "duplicate", "This PDF is already in your library."
                    ) from exc
                raise
            storage.put(doc.document_id, path)
            try:
                db.commit()
            except Exception:
                storage.delete(doc.document_id)
                raise
    return doc


def process(engine: Engine, document_id: str, *, quiet: bool = False) -> None:
    def advance(expected: str, **values) -> bool:
        with engine.begin() as connection:
            result = connection.execute(
                update(Document)
                .where(Document.document_id == document_id, Document.status == expected)
                .values(**values)
            )
            return result.rowcount == 1

    if not advance("queued", status="processing", progress=1):
        return
    try:
        stage = "processing"
        pages = []
        with pdf_source(document_id) as path, _pdf_lock, pymupdf.open(path) as pdf:
            for page in pdf:
                pages.append(page.get_text())
                if len(pages) % 10 == 0 and not advance(
                    "processing", progress=max(1, 75 * len(pages) // pdf.page_count)
                ):
                    return
            if advance("processing", status="extracting", progress=80):
                stage = "extracting"
                index_statements(engine, document_id, pdf, pages)
    except Exception:  # noqa: BLE001 - untrusted PDF failures must not leak tracebacks
        if not quiet:
            logger.error("PDF indexing failed")
        advance(
            stage,
            status="failed",
            error="Could not read all pages. Delete this document and upload a fresh copy.",
        )
