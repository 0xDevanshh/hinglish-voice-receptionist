import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from alembic.config import Config
from sqlalchemy import URL, create_engine, pool, text

from app.config import Settings
from app.database import DatabaseNotConfigured, direct_host, parse_database_url


class UnsafeTestDatabase(Exception):
    """The database tests must not run, because they clear the database they use."""


def get_safe_test_url(settings: Settings) -> URL:
    try:
        test_url = parse_database_url(settings.test_database_url.get_secret_value(), direct=True)
    except DatabaseNotConfigured:
        raise UnsafeTestDatabase("TEST_DATABASE_URL is missing or not valid") from None
    try:
        dev_url = parse_database_url(settings.database_url.get_secret_value())
    except DatabaseNotConfigured:
        raise UnsafeTestDatabase(
            "DATABASE_URL is missing or not valid, so the two databases cannot be compared"
        ) from None

    # Compare direct hosts, because Neon's pooled and direct hosts reach the same database.
    if direct_host(test_url.host) == direct_host(dev_url.host):
        raise UnsafeTestDatabase("TEST_DATABASE_URL and DATABASE_URL use the same host")
    return test_url


@contextmanager
def temporary_schema(settings: Settings) -> Iterator[URL]:
    """Create an empty schema in the test database, and delete it at the end.

    Each run has its own schema, so runs cannot disturb each other.
    """
    url = get_safe_test_url(settings)
    schema = f"test_{uuid.uuid4().hex}"
    engine = create_engine(url, poolclass=pool.NullPool, hide_parameters=True)
    with engine.begin() as connection:
        connection.execute(text(f"CREATE SCHEMA {schema}"))
    try:
        yield url.update_query_dict({"options": f"-csearch_path={schema}"})
    finally:
        with engine.begin() as connection:
            connection.execute(text(f"DROP SCHEMA {schema} CASCADE"))


def make_alembic_config(url: URL) -> Config:
    config = Config(Path(__file__).parents[1] / "alembic.ini")
    config.attributes["database_url"] = url
    return config
