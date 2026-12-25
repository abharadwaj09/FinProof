"""Add disclosure_items and fact_disclosure_links tables for Phase 16B."""

import sqlalchemy as sa
from alembic import op

revision = "d1a2b3c4e5f6"
down_revision = "c092bb713dd0"


def upgrade():
    op.create_table(
        "disclosure_items",
        sa.Column("disclosure_id", sa.String(), nullable=False),
        sa.Column("document_id", sa.String(), nullable=False),
        sa.Column("evidence_type", sa.String(), nullable=False),
        sa.Column("source_section", sa.String(), nullable=False),
        sa.Column("note_number", sa.String(), nullable=True),
        sa.Column("note_title", sa.String(), nullable=True),
        sa.Column("subsection_title", sa.String(), nullable=True),
        sa.Column("table_id", sa.String(), nullable=True),
        sa.Column("row_label", sa.String(), nullable=True),
        sa.Column("col_label", sa.String(), nullable=True),
        sa.Column("metric_key", sa.String(), nullable=True),
        sa.Column("text", sa.String(), nullable=False),
        sa.Column("numeric_value", sa.String(), nullable=True),
        sa.Column("unit", sa.String(), nullable=True),
        sa.Column("currency", sa.String(), nullable=True),
        sa.Column("scale", sa.BigInteger(), nullable=True),
        sa.Column("period", sa.String(), nullable=True),
        sa.Column("scope", sa.String(), nullable=True),
        sa.Column("qualifiers", sa.JSON(), nullable=True),
        sa.Column("pdf_page_index", sa.Integer(), nullable=False),
        sa.Column("printed_page_number", sa.Integer(), nullable=True),
        sa.Column("bbox", sa.JSON(), nullable=False),
        sa.Column("extraction_method", sa.String(), nullable=False),
        sa.Column("extraction_confidence", sa.Float(), nullable=False),
        sa.CheckConstraint("pdf_page_index >= 0"),
        sa.CheckConstraint("extraction_confidence BETWEEN 0 AND 1"),
        sa.ForeignKeyConstraint(["document_id"], ["documents.document_id"]),
        sa.PrimaryKeyConstraint("disclosure_id"),
    )
    op.create_index(
        "ix_disclosure_items_document_id",
        "disclosure_items",
        ["document_id"],
        unique=False,
    )
    op.create_index(
        "ix_disclosure_items_metric_key",
        "disclosure_items",
        ["metric_key"],
        unique=False,
    )

    op.create_table(
        "fact_disclosure_links",
        sa.Column("fact_id", sa.String(), nullable=False),
        sa.Column("disclosure_id", sa.String(), nullable=False),
        sa.Column("link_type", sa.String(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.ForeignKeyConstraint(["disclosure_id"], ["disclosure_items.disclosure_id"]),
        sa.ForeignKeyConstraint(["fact_id"], ["facts.fact_id"]),
        sa.PrimaryKeyConstraint("fact_id", "disclosure_id", "link_type"),
    )
    op.add_column(
        "documents",
        sa.Column(
            "disclosure_status",
            sa.String(),
            server_default="pending",
            nullable=True,
        ),
    )

    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE disclosure_items ENABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE fact_disclosure_links ENABLE ROW LEVEL SECURITY")


def downgrade():
    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE fact_disclosure_links DISABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE disclosure_items DISABLE ROW LEVEL SECURITY")
    op.drop_column("documents", "disclosure_status")
    op.drop_table("fact_disclosure_links")
    op.drop_index("ix_disclosure_items_metric_key", table_name="disclosure_items")
    op.drop_index("ix_disclosure_items_document_id", table_name="disclosure_items")
    op.drop_table("disclosure_items")
