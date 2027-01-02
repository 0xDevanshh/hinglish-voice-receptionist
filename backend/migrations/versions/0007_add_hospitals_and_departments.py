"""Add hospitals and departments, and put every doctor in one

Nothing is deleted. Existing doctors move to City Hospital, so their appointments, patients and
history stay as they are. Staff users have no department yet, and cannot log in until the
`assign` command gives them one.

Revision ID: 0007
Revises: 0006
Create Date: 2027-01-02
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

# The same names as in app/seed.py, which then adds what is missing.
FIRST_HOSPITAL = "City Hospital"
DEPARTMENTS = ["General Medicine", "Cardiology", "Orthopaedics", "Paediatrics"]
# Part of a speciality, and its department. Every other doctor goes to General Medicine.
SPECIALITIES = {
    "%cardio%": "Cardiology",
    "%ortho%": "Orthopaedics",
    "%pa_diatric%": "Paediatrics",  # Not only "paed", which is also in "Orthopaedic"
}


def upgrade() -> None:
    op.create_table(
        "hospitals",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.UniqueConstraint("name", name="uq_hospitals_name"),
    )
    op.create_table(
        "departments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("hospital_id", sa.Integer(), sa.ForeignKey("hospitals.id"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.UniqueConstraint("hospital_id", "name", name="uq_departments_hospital_id_name"),
    )
    op.add_column("doctors", sa.Column("department_id", sa.Integer()))
    _move_existing_doctors()
    op.alter_column("doctors", "department_id", nullable=False)
    op.create_foreign_key(
        "fk_doctors_department_id", "doctors", "departments", ["department_id"], ["id"]
    )
    op.create_index("ix_doctors_department_id", "doctors", ["department_id"])

    op.add_column("staff_users", sa.Column("name", sa.String(100)))
    op.add_column("staff_users", sa.Column("department_id", sa.Integer()))
    op.create_foreign_key(
        "fk_staff_users_department_id", "staff_users", "departments", ["department_id"], ["id"]
    )
    op.create_index("ix_staff_users_department_id", "staff_users", ["department_id"])


def _move_existing_doctors() -> None:
    connection = op.get_bind()
    if not connection.scalar(sa.text("SELECT count(*) FROM doctors")):
        return  # A new database, which the seed command fills.
    hospital_id = connection.scalar(
        sa.text("INSERT INTO hospitals (name) VALUES (:name) RETURNING id"),
        {"name": FIRST_HOSPITAL},
    )
    ids = {
        name: connection.scalar(
            sa.text("INSERT INTO departments (hospital_id, name) VALUES (:h, :name) RETURNING id"),
            {"h": hospital_id, "name": name},
        )
        for name in DEPARTMENTS
    }
    connection.execute(
        sa.text("UPDATE doctors SET department_id = :id"), {"id": ids["General Medicine"]}
    )
    for pattern, department in SPECIALITIES.items():
        connection.execute(
            sa.text("UPDATE doctors SET department_id = :id WHERE speciality ILIKE :pattern"),
            {"id": ids[department], "pattern": pattern},
        )


def downgrade() -> None:
    op.drop_index("ix_staff_users_department_id", "staff_users")
    op.drop_constraint("fk_staff_users_department_id", "staff_users")
    op.drop_column("staff_users", "department_id")
    op.drop_column("staff_users", "name")
    op.drop_index("ix_doctors_department_id", "doctors")
    op.drop_constraint("fk_doctors_department_id", "doctors")
    op.drop_column("doctors", "department_id")
    op.drop_table("departments")
    op.drop_table("hospitals")
