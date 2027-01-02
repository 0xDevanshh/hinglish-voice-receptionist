"""Count voice calls per day

This only adds a table.

Revision ID: 0008
Revises: 0007
Create Date: 2027-01-02
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "call_counts",
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("calls", sa.Integer(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("call_counts")
