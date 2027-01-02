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
    [("0001", "unknown"), ("0002", "chat"), ("0003", "chat"), ("0005", "chat")],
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
        connection.execute(text("DELETE FROM appointments"))
        connection.execute(text("DELETE FROM doctors"))
    assert [tuple(row) for row in rows] == [("Old Patient", "booked", source, None)]
