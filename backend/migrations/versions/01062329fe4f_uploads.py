"""uploads

Revision ID: 01062329fe4f
Revises: 3a9dadd9c171
Create Date: 2026-12-20 16:07:57.412893

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "01062329fe4f"
down_revision: str | Sequence[str] | None = "3a9dadd9c171"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("documents", sa.Column("session_hash", sa.String(), nullable=True))
    op.add_column("documents", sa.Column("sha256", sa.String(), nullable=True))
    op.add_column(
        "documents",
        sa.Column("status", sa.String(), server_default="queued", nullable=False),
    )
    op.add_column(
        "documents",
        sa.Column("progress", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column("documents", sa.Column("error", sa.String(), nullable=True))
    op.add_column("documents", sa.Column("page_count", sa.Integer(), nullable=True))
    op.add_column("documents", sa.Column("page_text", sa.JSON(), nullable=True))
    op.create_index(
        "uq_session_pdf", "documents", ["session_hash", "sha256"], unique=True
    )
    op.add_column("query_traces", sa.Column("document_id", sa.String(), nullable=True))
    op.create_index(
        op.f("ix_query_traces_document_id"),
        "query_traces",
        ["document_id"],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f("ix_query_traces_document_id"), table_name="query_traces")
    op.drop_column("query_traces", "document_id")
    op.drop_index("uq_session_pdf", table_name="documents")
    op.drop_column("documents", "page_text")
    op.drop_column("documents", "page_count")
    op.drop_column("documents", "error")
    op.drop_column("documents", "progress")
    op.drop_column("documents", "status")
    op.drop_column("documents", "sha256")
    op.drop_column("documents", "session_hash")
