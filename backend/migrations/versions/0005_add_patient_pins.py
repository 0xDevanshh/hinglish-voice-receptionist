"""Add patients who are known by mobile number and PIN

This only adds. Existing appointments are kept and stay without a patient.

Revision ID: 0005
Revises: 0004
Create Date: 2027-01-01
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

ACTIONS = "ck_appointment_events_action"


def _time(name: str, **options: object) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), **options)


def upgrade() -> None:
    op.create_table(
        "patients",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("phone", sa.String(13), nullable=False),
        sa.Column("pin_hash", sa.String(255), nullable=False),
        _time("created_at", server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("phone", name="uq_patients_phone"),
    )
    op.create_table(
        "patient_logins",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("patients.id", ondelete="CASCADE"),
            nullable=False,
        ),
        _time("created_at", server_default=sa.func.now(), nullable=False),
        _time("last_used_at", nullable=False),
        _time("expires_at", nullable=False),
    )
    op.create_index("ix_patient_logins_user_id", "patient_logins", ["user_id"])
    op.create_table(
        "pin_attempts",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("failures", sa.Integer(), nullable=False),
        _time("last_failed_at", nullable=False),
        _time("locked_until"),
    )
    op.add_column("appointments", sa.Column("patient_id", sa.Integer()))
    op.create_foreign_key(
        "fk_appointments_patient_id", "appointments", "patients", ["patient_id"], ["id"]
    )
    op.create_index("ix_appointments_patient_id", "appointments", ["patient_id", "start_time"])
    op.drop_constraint(ACTIONS, "appointment_events")
    op.create_check_constraint(
        ACTIONS,
        "appointment_events",
        "action IN ('booked', 'rescheduled', 'cancelled', 'pin_reset')",
    )


def downgrade() -> None:
    op.execute("DELETE FROM appointment_events WHERE action = 'pin_reset'")
    op.drop_constraint(ACTIONS, "appointment_events")
    op.create_check_constraint(
        ACTIONS, "appointment_events", "action IN ('booked', 'rescheduled', 'cancelled')"
    )
    op.drop_index("ix_appointments_patient_id", "appointments")
    op.drop_constraint("fk_appointments_patient_id", "appointments")
    op.drop_column("appointments", "patient_id")
    op.drop_table("pin_attempts")
    op.drop_table("patient_logins")
    op.drop_table("patients")
