"""Add a name and mobile number to patient accounts

Existing accounts have neither yet. They add them before their first call.

Revision ID: 0004
Revises: 0003
Create Date: 2027-01-01
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("patient_users", sa.Column("name", sa.String(100)))
    op.add_column("patient_users", sa.Column("phone", sa.String(13)))


def downgrade() -> None:
    op.drop_column("patient_users", "phone")
    op.drop_column("patient_users", "name")
