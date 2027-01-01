"""Create doctors, doctor_schedules and appointments

Revision ID: 0001
Revises:
Create Date: 2027-01-01
"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "doctors",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("speciality", sa.String(100), nullable=False),
        sa.Column("active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
    )
    op.create_table(
        "doctor_schedules",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("doctor_id", sa.Integer(), sa.ForeignKey("doctors.id"), nullable=False),
        sa.Column("weekday", sa.SmallInteger(), nullable=False),
        sa.Column("start_time", sa.Time(), nullable=False),
        sa.Column("end_time", sa.Time(), nullable=False),
        sa.UniqueConstraint(
            "doctor_id", "weekday", "start_time", name="uq_doctor_schedules_period"
        ),
        sa.CheckConstraint("weekday BETWEEN 0 AND 6", name="ck_doctor_schedules_weekday"),
        sa.CheckConstraint("start_time < end_time", name="ck_doctor_schedules_order"),
        sa.CheckConstraint(
            "extract(epoch FROM start_time) % 1800 = 0 AND extract(epoch FROM end_time) % 1800 = 0",
            name="ck_doctor_schedules_half_hour",
        ),
    )
    op.create_table(
        "appointments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("doctor_id", sa.Integer(), sa.ForeignKey("doctors.id"), nullable=False),
        sa.Column("patient_name", sa.String(100), nullable=False),
        sa.Column("patient_phone", sa.String(13), nullable=False),
        sa.Column("start_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(10), server_default=sa.text("'booked'"), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("status IN ('booked', 'cancelled')", name="ck_appointments_status"),
        sa.CheckConstraint(
            "extract(epoch FROM start_time) % 1800 = 0", name="ck_appointments_half_hour"
        ),
    )
    op.create_index(
        "uq_appointments_doctor_start_booked",
        "appointments",
        ["doctor_id", "start_time"],
        unique=True,
        postgresql_where=sa.text("status = 'booked'"),
    )
    op.create_index(
        "ix_appointments_patient_phone", "appointments", ["patient_phone", "start_time"]
    )


def downgrade() -> None:
    op.drop_table("appointments")
    op.drop_table("doctor_schedules")
    op.drop_table("doctors")
