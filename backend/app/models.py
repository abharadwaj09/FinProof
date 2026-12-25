from datetime import date
from decimal import Decimal
from uuid import uuid4

import sqlalchemy as sa
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class DecimalString(sa.TypeDecorator):
    impl = sa.String
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if not isinstance(value, Decimal) or not value.is_finite():
            raise ValueError("Expected a finite Decimal")
        return format(value, "f")

    def process_result_value(self, value, dialect):
        return Decimal(value) if value is not None else None


def primary_key():
    return mapped_column(sa.String, primary_key=True, default=lambda: str(uuid4()))


class Document(Base):
    __tablename__ = "documents"
    document_id: Mapped[str] = primary_key()
    __table_args__ = (
        sa.Index("uq_session_pdf", "session_hash", "sha256", unique=True),
    )
    session_hash: Mapped[str | None]
    sha256: Mapped[str | None]
    status: Mapped[str] = mapped_column(server_default="queued")
    progress: Mapped[int] = mapped_column(server_default="0")
    disclosure_status: Mapped[str | None] = mapped_column(
        server_default="pending", nullable=True
    )
    error: Mapped[str | None]
    page_count: Mapped[int | None]
    page_text: Mapped[list[str] | None] = mapped_column(sa.JSON, deferred=True)
    statements: Mapped[list[dict] | None] = mapped_column(sa.JSON, deferred=True)
    filename: Mapped[str]
    company: Mapped[str]
    form: Mapped[str | None] = mapped_column(nullable=True)
    fiscal_year: Mapped[str | None] = mapped_column(nullable=True)
    fiscal_period_end: Mapped[date | None] = mapped_column(nullable=True)
    currency: Mapped[str | None] = mapped_column(nullable=True)
    reporting_scope: Mapped[str | None] = mapped_column(nullable=True)
    accounting_basis: Mapped[str | None] = mapped_column(nullable=True)
    source_provenance: Mapped[str | None] = mapped_column(nullable=True)


class Fact(Base):
    __tablename__ = "facts"
    __table_args__ = (
        sa.CheckConstraint("pdf_page_index >= 0"),
        sa.CheckConstraint("extraction_confidence BETWEEN 0 AND 1"),
    )
    fact_id: Mapped[str] = primary_key()
    document_id: Mapped[str] = mapped_column(
        sa.ForeignKey("documents.document_id"), index=True
    )
    company: Mapped[str]
    statement: Mapped[str | None]
    section: Mapped[str | None]
    metric_raw: Mapped[str]
    metric_normalized: Mapped[str | None]
    value: Mapped[Decimal] = mapped_column(DecimalString)
    raw_text: Mapped[str]
    scale: Mapped[int] = mapped_column(sa.BigInteger)
    currency: Mapped[str | None]
    fact_type: Mapped[str] = mapped_column(
        sa.Enum(
            "monetary",
            "percent",
            "ratio",
            "per_share",
            "count",
            name="fact_type",
            native_enum=False,
            create_constraint=True,
            validate_strings=True,
        )
    )
    period: Mapped[str]
    period_start_date: Mapped[date | None]
    period_end_date: Mapped[date | None]
    period_type: Mapped[str]
    scope: Mapped[str]
    reporting_basis: Mapped[str]
    restated: Mapped[bool] = mapped_column(default=False)
    pdf_page_index: Mapped[int]
    printed_page_number: Mapped[int | None]
    table_id: Mapped[str | None]
    row: Mapped[int | None]
    col: Mapped[int | None]
    bbox: Mapped[list[float]] = mapped_column(sa.JSON)
    extraction_method: Mapped[str]
    extraction_confidence: Mapped[float]


class FactRelation(Base):
    __tablename__ = "fact_relations"
    source_id: Mapped[str] = mapped_column(
        sa.ForeignKey("facts.fact_id"), primary_key=True
    )
    target_id: Mapped[str] = mapped_column(
        sa.ForeignKey("facts.fact_id"), primary_key=True
    )
    relation: Mapped[str] = mapped_column(primary_key=True)


class DisclosureItem(Base):
    __tablename__ = "disclosure_items"
    __table_args__ = (
        sa.CheckConstraint("pdf_page_index >= 0"),
        sa.CheckConstraint("extraction_confidence BETWEEN 0 AND 1"),
    )
    disclosure_id: Mapped[str] = primary_key()
    document_id: Mapped[str] = mapped_column(
        sa.ForeignKey("documents.document_id"), index=True
    )
    evidence_type: Mapped[str]
    source_section: Mapped[str]
    note_number: Mapped[str | None]
    note_title: Mapped[str | None]
    subsection_title: Mapped[str | None]
    table_id: Mapped[str | None]
    row_label: Mapped[str | None]
    col_label: Mapped[str | None]
    metric_key: Mapped[str | None] = mapped_column(index=True)
    text: Mapped[str]
    numeric_value: Mapped[Decimal | None] = mapped_column(DecimalString)
    unit: Mapped[str | None]
    currency: Mapped[str | None]
    scale: Mapped[int | None] = mapped_column(sa.BigInteger)
    period: Mapped[str | None]
    scope: Mapped[str | None]
    qualifiers: Mapped[dict | None] = mapped_column(sa.JSON)
    pdf_page_index: Mapped[int]
    printed_page_number: Mapped[int | None]
    bbox: Mapped[list[float]] = mapped_column(sa.JSON)
    extraction_method: Mapped[str]
    extraction_confidence: Mapped[float]


class FactDisclosureLink(Base):
    __tablename__ = "fact_disclosure_links"
    fact_id: Mapped[str] = mapped_column(
        sa.ForeignKey("facts.fact_id"), primary_key=True
    )
    disclosure_id: Mapped[str] = mapped_column(
        sa.ForeignKey("disclosure_items.disclosure_id"), primary_key=True
    )
    link_type: Mapped[str] = mapped_column(primary_key=True)
    confidence: Mapped[float]


class EvidenceEmbedding(Base):
    __tablename__ = "evidence_embeddings"
    __table_args__ = (
        sa.Index("ix_evidence_embeddings_doc_model", "document_id", "model_version"),
    )
    embedding_id: Mapped[str] = primary_key()
    document_id: Mapped[str] = mapped_column(
        sa.ForeignKey("documents.document_id", ondelete="CASCADE"), index=True
    )
    evidence_id: Mapped[str]
    evidence_kind: Mapped[str]
    model_version: Mapped[str]
    vector: Mapped[list[float]] = mapped_column(sa.JSON)


class QueryTrace(Base):
    __tablename__ = "query_traces"
    trace_id: Mapped[str] = primary_key()
    document_id: Mapped[str | None] = mapped_column(index=True)
    question: Mapped[str]
    result: Mapped[dict] = mapped_column(sa.JSON)
