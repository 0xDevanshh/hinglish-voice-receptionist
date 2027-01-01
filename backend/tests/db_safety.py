from sqlalchemy import URL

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
