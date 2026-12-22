"""Deny direct client access to all FinProof tables on PostgreSQL."""

from alembic import op

revision = "c092bb713dd0"
down_revision = "ba042b22f311"

TABLES = ("documents", "facts", "fact_relations", "query_traces", "alembic_version")


def upgrade():
    if op.get_bind().dialect.name == "postgresql":
        for table in TABLES:
            op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")


def downgrade():
    if op.get_bind().dialect.name == "postgresql":
        for table in TABLES:
            op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
