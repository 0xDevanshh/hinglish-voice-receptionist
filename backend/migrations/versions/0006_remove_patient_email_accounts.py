"""Remove the patients' email accounts and the unused browser links

No appointment is deleted. The ones made with an email account are then visible to staff only.

Revision ID: 0006
Revises: 0005
Create Date: 2027-01-01
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def _time(name: str, **options: object) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), **options)


def upgrade() -> None:
    op.drop_index("ix_appointments_claim_hash", "appointments")
    op.drop_constraint("ck_appointments_claim", "appointments")
    op.drop_column("appointments", "claim_expires_at")
    op.drop_column("appointments", "claim_hash")
    op.drop_index("ix_appointments_patient_user_id", "appointments")
    op.drop_constraint("fk_appointments_patient_user_id", "appointments")
    op.drop_column("appointments", "patient_user_id")
    op.drop_table("patient_sessions")
    op.drop_table("patient_users")


def downgrade() -> None:
    """Brings back the empty tables and columns. The old accounts themselves are gone."""
    op.create_table(
        "patient_users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        _time("created_at", server_default=sa.func.now(), nullable=False),
        sa.Column("name", sa.String(100)),
        sa.Column("phone", sa.String(13)),
        sa.UniqueConstraint("email", name="uq_patient_users_email"),
        sa.CheckConstraint("email = lower(email)", name="ck_patient_users_email_lower"),
    )
    op.create_table(
        "patient_sessions",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("patient_users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        _time("created_at", server_default=sa.func.now(), nullable=False),
        _time("last_used_at", nullable=False),
        _time("expires_at", nullable=False),
    )
    op.create_index("ix_patient_sessions_user_id", "patient_sessions", ["user_id"])
    op.add_column("appointments", sa.Column("patient_user_id", sa.Integer()))
    op.add_column("appointments", sa.Column("claim_hash", sa.String(64)))
    op.add_column("appointments", _time("claim_expires_at"))
    op.create_foreign_key(
        "fk_appointments_patient_user_id",
        "appointments",
        "patient_users",
        ["patient_user_id"],
        ["id"],
    )
    op.create_index(
        "ix_appointments_patient_user_id", "appointments", ["patient_user_id", "start_time"]
    )
    op.create_check_constraint(
        "ck_appointments_claim",
        "appointments",
        "claim_hash IS NULL OR (patient_user_id IS NULL AND claim_expires_at IS NOT NULL)",
    )
    op.create_index("ix_appointments_claim_hash", "appointments", ["claim_hash"])
