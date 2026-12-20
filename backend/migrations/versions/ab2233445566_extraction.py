"""Preserve source tables and allow unmapped metrics and year-only headers."""

import sqlalchemy as sa
from alembic import op

revision = "ab2233445566"
down_revision = "01062329fe4f"


def change_facts(nullable):
    # SQLite recreates the parent table. Preserve dependent edges across the swap.
    sqlite = op.get_bind().dialect.name == "sqlite"
    checks = ()
    if sqlite:
        op.execute("CREATE TEMP TABLE saved_edges AS SELECT * FROM fact_relations")
        op.execute("DELETE FROM fact_relations")
        checks = (
            sa.CheckConstraint("pdf_page_index >= 0"),
            sa.CheckConstraint("extraction_confidence BETWEEN 0 AND 1"),
        )
    with op.batch_alter_table("facts", table_args=checks) as batch:
        batch.alter_column(
            "metric_normalized", existing_type=sa.String(), nullable=nullable
        )
        batch.alter_column(
            "period_end_date", existing_type=sa.Date(), nullable=nullable
        )
    if sqlite:
        op.execute("INSERT INTO fact_relations SELECT * FROM saved_edges")
        op.execute("DROP TABLE saved_edges")


def upgrade():
    op.add_column("documents", sa.Column("statements", sa.JSON()))
    change_facts(True)


def downgrade():
    # Remove derived facts that cannot be represented by the previous schema.
    invalid = "SELECT fact_id FROM facts WHERE metric_normalized IS NULL OR period_end_date IS NULL"
    op.execute(
        f"DELETE FROM fact_relations WHERE source_id IN ({invalid}) OR target_id IN ({invalid})"
    )
    op.execute(f"DELETE FROM facts WHERE fact_id IN ({invalid})")
    change_facts(False)
    op.drop_column("documents", "statements")
