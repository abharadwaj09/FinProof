"""Retain statement and section for extracted facts."""

import sqlalchemy as sa
from alembic import op

revision = "ba042b22f311"
down_revision = "ab2233445566"


def upgrade():
    op.add_column("facts", sa.Column("statement", sa.String()))
    op.add_column("facts", sa.Column("section", sa.String()))


def downgrade():
    op.drop_column("facts", "section")
    op.drop_column("facts", "statement")
