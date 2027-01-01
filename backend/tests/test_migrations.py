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


def test_upgrade_keeps_existing_appointments(
    migrated_database: URL, alembic_config: Config
) -> None:
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "0001")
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

    command.upgrade(alembic_config, "head")

    with engine.begin() as connection:
        rows = connection.execute(
            text("SELECT patient_name, status, source FROM appointments")
        ).all()
        connection.execute(text("DELETE FROM appointments"))
        connection.execute(text("DELETE FROM doctors"))
    assert [tuple(row) for row in rows] == [("Old Patient", "booked", "unknown")]
