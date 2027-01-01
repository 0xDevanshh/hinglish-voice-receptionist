"""Add staff logins, and the source and history of appointments

Existing appointments are kept, and their source becomes "unknown".

Revision ID: 0002
Revises: 0001
Create Date: 2027-01-01
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def _time(name: str, **options: object) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), **options)


def upgrade() -> None:
    op.add_column(
        "appointments",
        sa.Column("source", sa.String(10), server_default=sa.text("'unknown'"), nullable=False),
    )
    op.create_check_constraint(
        "ck_appointments_source",
        "appointments",
        "source IN ('voice', 'chat', 'staff', 'unknown')",
    )
    op.create_index("ix_appointments_start_time", "appointments", ["start_time"])
    op.create_index("ix_appointments_created_at", "appointments", ["created_at"])

    op.create_table(
        "staff_users",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("role", sa.String(10), nullable=False),
        sa.Column("active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        _time("created_at", server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("email", name="uq_staff_users_email"),
        sa.CheckConstraint("email = lower(email)", name="ck_staff_users_email_lower"),
        sa.CheckConstraint("role IN ('staff', 'viewer')", name="ck_staff_users_role"),
    )
    op.create_table(
        "staff_sessions",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("staff_users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        _time("created_at", server_default=sa.func.now(), nullable=False),
        _time("last_used_at", nullable=False),
        _time("expires_at", nullable=False),
    )
    op.create_index("ix_staff_sessions_user_id", "staff_sessions", ["user_id"])

    op.create_table(
        "appointment_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("appointment_id", sa.Uuid(), sa.ForeignKey("appointments.id"), nullable=False),
        sa.Column("action", sa.String(12), nullable=False),
        sa.Column("actor", sa.String(10), nullable=False),
        sa.Column("staff_user_id", sa.Integer(), sa.ForeignKey("staff_users.id")),
        _time("old_start_time"),
        _time("new_start_time"),
        _time("created_at", server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint(
            "action IN ('booked', 'rescheduled', 'cancelled')", name="ck_appointment_events_action"
        ),
        sa.CheckConstraint(
            "actor IN ('voice', 'chat', 'staff', 'unknown')", name="ck_appointment_events_actor"
        ),
    )
    op.create_index("ix_appointment_events_created_at", "appointment_events", ["created_at"])
    op.create_index(
        "ix_appointment_events_appointment_id", "appointment_events", ["appointment_id"]
    )


def downgrade() -> None:
    op.drop_table("appointment_events")
    op.drop_table("staff_sessions")
    op.drop_table("staff_users")
    op.drop_index("ix_appointments_created_at", "appointments")
    op.drop_index("ix_appointments_start_time", "appointments")
    op.drop_constraint("ck_appointments_source", "appointments")
    op.drop_column("appointments", "source")
