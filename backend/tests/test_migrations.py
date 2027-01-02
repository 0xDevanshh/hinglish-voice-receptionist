import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import URL, create_engine, pool, text

pytestmark = pytest.mark.db


def test_migrations_match_models_and_can_be_reversed(
    migrated_database: object, alembic_config: Config
) -> None:
    command.check(alembic_config)
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "head")


@pytest.mark.parametrize(
    ("version", "source"),
    [("0001", "unknown"), ("0002", "chat"), ("0003", "chat"), ("0005", "chat"), ("0006", "chat")],
)
def test_upgrade_keeps_existing_appointments(
    migrated_database: URL, alembic_config: Config, version: str, source: str
) -> None:
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, version)
    engine = create_engine(migrated_database, poolclass=pool.NullPool, hide_parameters=True)
    with engine.begin() as connection:
        connection.execute(
            text("INSERT INTO doctors (id, name, speciality) VALUES (1, 'Dr. Old', 'Testing')")
        )
        connection.execute(
            text(
                "INSERT INTO appointments (id, doctor_id, patient_name, patient_phone, start_time)"
                " VALUES (gen_random_uuid(), 1, 'Old Patient', '+919000000001',"
                " '2026-12-31 10:00+05:30')"
            )
        )
        if version != "0001":
            connection.execute(text("UPDATE appointments SET source = 'chat'"))
        if version == "0006":
            connection.execute(
                text(
                    "INSERT INTO staff_users (email, password_hash, role)"
                    " VALUES ('old@clinic.test', 'x', 'staff')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO doctors (id, name, speciality) VALUES"
                    " (2, 'Dr. Heart', 'Cardiologist'), (3, 'Dr. Bone', 'Orthopaedic Surgeon')"
                )
            )
        if version == "0005":  # It belonged to an email account, which is removed
            connection.execute(
                text(
                    "INSERT INTO patient_users (id, email, password_hash)"
                    " VALUES (1, 'old@patient.test', 'x')"
                )
            )
            connection.execute(text("UPDATE appointments SET patient_user_id = 1"))
        if version == "0003":  # Still waiting for a browser to claim it
            connection.execute(
                text("UPDATE appointments SET claim_hash = 'x', claim_expires_at = now()")
            )

    command.upgrade(alembic_config, "head")

    with engine.begin() as connection:
        rows = connection.execute(
            text("SELECT patient_name, status, source, patient_id FROM appointments")
        ).all()
        places = connection.execute(
            text(
                "SELECT d.id, h.name, p.name FROM doctors d JOIN departments p"
                " ON p.id = d.department_id JOIN hospitals h ON h.id = p.hospital_id ORDER BY d.id"
            )
        ).all()
        departments = connection.scalar(text("SELECT count(*) FROM departments"))
        staff = connection.execute(text("SELECT email, department_id FROM staff_users")).all()
        for table in ("appointments", "doctors", "staff_users", "departments", "hospitals"):
            connection.execute(text(f"DELETE FROM {table}"))
    assert [tuple(row) for row in rows] == [("Old Patient", "booked", source, None)]
    names = ["General Medicine"]
    if version == "0006":
        names += ["Cardiology", "Orthopaedics"]
        assert [tuple(row) for row in staff] == [("old@clinic.test", None)]  # Must be assigned
    assert [tuple(row)[1:] for row in places] == [("City Hospital", name) for name in names]
    assert departments == 4
