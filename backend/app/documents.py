import os
from pathlib import Path
from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    Form,
    Header,
    Request,
    UploadFile,
)
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from . import jobs
from .models import Document, Fact, FactRelation, QueryTrace
from .pipeline import UploadError, process, register, session_key
from .seed import DIGEST, published
from .storage import pdf_source, storage_backend


class Problem(BaseModel):
    code: str
    message: str


class Status(BaseModel):
    stage: Literal["queued", "processing", "extracting", "ready", "failed"] = Field(
        validation_alias="status"
    )
    progress: int = Field(ge=0, le=100)
    error: str | None


class Summary(BaseModel):
    form: str | None = None
    has_facts: bool | None = None
    is_sample: bool = False
    document_id: str
    filename: str
    company: str
    page_count: int
    status: Literal["queued", "processing", "extracting", "ready", "failed"]


def upload_error(request: Request, exc: UploadError):
    return JSONResponse(
        status_code=exc.status, content={"code": exc.code, "message": str(exc)}
    )


def database(request: Request):
    with Session(request.app.state.engine) as db:
        yield db


DB = Annotated[Session, Depends(database)]
SessionID = Annotated[
    str, Header(alias="X-Session-Id", pattern=r"^[a-zA-Z0-9_-]{1,128}$")
]
router = APIRouter(
    prefix="/documents",
    tags=["Documents"],
    responses={422: {"model": Problem, "description": "Invalid request"}},
)


def readable(session_id: str):
    return or_(Document.session_hash == session_key(session_id), published())


@router.get("/demo", response_model=Summary | None, responses={503: {"model": Problem}})
def demo(session_id: SessionID, db: DB):
    doc = db.scalar(select(Document).where(published()))
    if doc is None and os.getenv("STORAGE_BACKEND") == "supabase":
        raise UploadError(
            503,
            "demo_unavailable",
            "The Apple demo has not been seeded. Upload a report or ask the operator to run seed_demo.py.",
        )
    if doc is not None:
        return Summary.model_validate(doc, from_attributes=True).model_copy(
            update={"is_sample": True}
        )


def owned(document_id: str, session_id: SessionID, db: DB) -> Document:
    doc = db.scalar(
        select(Document).where(
            Document.document_id == document_id, readable(session_id)
        )
    )
    if doc is None:
        raise UploadError(404, "not_found", "Document not found.")
    return doc


Owned = Annotated[Document, Depends(owned)]
missing = {404: {"model": Problem}}


@router.post(
    "",
    status_code=202,
    response_model=Summary,
    responses={
        409: {"model": Problem, "description": "Duplicate PDF"},
        413: {"model": Problem, "description": "File exceeds MAX_UPLOAD_BYTES"},
        415: {"model": Problem, "description": "Missing PDF signature"},
        422: {
            "model": Problem,
            "description": "Empty, corrupted, encrypted or low-text PDF, or invalid request",
        },
    },
)
def upload(
    request: Request,
    session_id: SessionID,
    file: UploadFile,
    tasks: BackgroundTasks,
    company: Annotated[str, Form(max_length=200)] = "",
):
    engine = request.app.state.engine
    doc = register(
        engine, session_id, file.file, file.filename or "report.pdf", company
    )
    if not jobs.enabled():
        tasks.add_task(process, engine, doc.document_id)
    return doc


@router.get("", response_model=list[Summary])
def documents(session_id: SessionID, db: DB):
    # A completed text index alone does not mean we found statement figures.
    found = (
        select(Fact.fact_id).where(Fact.document_id == Document.document_id).exists()
    )
    rows = db.execute(
        select(Document, found, Document.statements[0]["form"].as_string()).where(
            Document.session_hash == session_key(session_id)
        )
    )
    return [
        Summary.model_validate(doc, from_attributes=True).model_copy(
            update={
                "form": form,
                "has_facts": has_facts if doc.status == "ready" else None,
                "is_sample": doc.sha256 == DIGEST,
            }
        )
        for doc, has_facts, form in rows
    ]


@router.get("/{document_id}/status", response_model=Status, responses=missing)
def status(doc: Owned):
    return doc


def owned_pdf(doc: Owned):
    try:
        with pdf_source(doc.document_id) as path:
            yield path
    except FileNotFoundError as exc:
        raise UploadError(404, "not_found", "PDF not found.") from exc


@router.get(
    "/{document_id}/pdf",
    response_class=FileResponse,
    responses={
        **missing,
        200: {
            "content": {
                "application/pdf": {"schema": {"type": "string", "format": "binary"}}
            }
        },
    },
)
def pdf(doc: Owned, path: Annotated[Path, Depends(owned_pdf)]):
    return FileResponse(
        path,
        media_type="application/pdf",
        filename=doc.filename,
        content_disposition_type="inline",
        headers={"Cache-Control": "private, no-store"},
    )


def references(result: dict, document_id: str, facts: set[str]) -> bool:
    # Phase 1 traces predate the document_id column. Also cover multi-report answers.
    if document_id in (result.get("document_ids") or []):
        return True
    for key in ("citations", "operands"):
        for item in result.get(key) or []:
            if isinstance(item, dict):
                if (
                    item.get("document_id") == document_id
                    or item.get("fact_id") in facts
                ):
                    return True
            elif item in facts:
                return True
    return False


@router.delete("/{document_id}", status_code=204, responses=missing)
def remove(doc: Owned, db: DB, session_id: SessionID):
    if doc.session_hash != session_key(session_id):
        raise UploadError(404, "not_found", "Document not found.")
    key = doc.document_id
    ids = set(db.scalars(select(Fact.fact_id).where(Fact.document_id == key)))
    for trace in db.scalars(select(QueryTrace)):
        if trace.document_id == key or references(trace.result, key, ids):
            db.delete(trace)
    if ids:
        db.execute(
            delete(FactRelation).where(
                or_(FactRelation.source_id.in_(ids), FactRelation.target_id.in_(ids))
            )
        )
        db.execute(delete(Fact).where(Fact.document_id == key))
    db.delete(doc)
    db.flush()
    storage_backend().delete(key)
    db.commit()
