"""Add document reporting metadata columns and evidence_embeddings table for Phase 16C."""

import sqlalchemy as sa
from alembic import op

revision = "e2f3a4b5c6d7"
down_revision = "d1a2b3c4e5f6"


def upgrade():
    for name, col_type in (
        ("form", sa.String()),
        ("fiscal_year", sa.String()),
        ("fiscal_period_end", sa.Date()),
        ("currency", sa.String()),
        ("reporting_scope", sa.String()),
        ("accounting_basis", sa.String()),
        ("source_provenance", sa.String()),
    ):
        op.add_column("documents", sa.Column(name, col_type, nullable=True))

    op.create_table(
        "evidence_embeddings",
        sa.Column("embedding_id", sa.String(), nullable=False),
        sa.Column("document_id", sa.String(), nullable=False),
        sa.Column("evidence_id", sa.String(), nullable=False),
        sa.Column("evidence_kind", sa.String(), nullable=False),
        sa.Column("model_version", sa.String(), nullable=False),
        sa.Column("vector", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(
            ["document_id"], ["documents.document_id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("embedding_id"),
    )
    op.create_index(
        "ix_evidence_embeddings_document_id",
        "evidence_embeddings",
        ["document_id"],
        unique=False,
    )
    op.create_index(
        "ix_evidence_embeddings_doc_model",
        "evidence_embeddings",
        ["document_id", "model_version"],
        unique=False,
    )

    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE evidence_embeddings ENABLE ROW LEVEL SECURITY")


def downgrade():
    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE evidence_embeddings DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_evidence_embeddings_doc_model", table_name="evidence_embeddings")
    op.drop_index(
        "ix_evidence_embeddings_document_id", table_name="evidence_embeddings"
    )
    op.drop_table("evidence_embeddings")
    for name in (
        "source_provenance",
        "accounting_basis",
        "reporting_scope",
        "currency",
        "fiscal_period_end",
        "fiscal_year",
        "form",
    ):
        op.drop_column("documents", name)
