"""Alembic setup. Commands use DATABASE_URL; the tests pass their own URL instead."""

from alembic import context
from sqlalchemy import create_engine, pool

from app.config import get_settings
from app.database import CONNECT_TIMEOUT_SECONDS, parse_database_url
from app.models import Base
from app.redaction import install as hide_secrets


def run_migrations() -> None:
    if context.is_offline_mode():
        raise RuntimeError("Offline migrations are not supported")

    url = context.config.attributes.get("database_url") or parse_database_url(
        get_settings().database_url.get_secret_value(), direct=True
    )
    engine = create_engine(
        url,
        poolclass=pool.NullPool,
        connect_args={"connect_timeout": CONNECT_TIMEOUT_SECONDS},
        hide_parameters=True,
    )
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()


hide_secrets()
run_migrations()
