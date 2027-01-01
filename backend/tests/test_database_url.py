import logging

import pytest

from app.config import Settings
from app.database import DatabaseNotConfigured, parse_database_url


@pytest.mark.parametrize("scheme", ["postgresql", "postgres"])
def test_neon_url_uses_psycopg(scheme: str) -> None:
    url = parse_database_url(f"{scheme}://user:p%40ss@host.example.com/db?sslmode=require")

    assert url.drivername == "postgresql+psycopg"
    assert url.password == "p@ss"
    assert url.query["sslmode"] == "require"


@pytest.mark.parametrize("query", ["", "?sslmode=disable", "?sslmode=prefer"])
def test_ssl_cannot_be_turned_off(query: str) -> None:
    url = parse_database_url(f"postgresql://user:fake@host.example.com/db{query}")

    assert url.query["sslmode"] == "require"


def test_stricter_ssl_and_other_options_are_kept() -> None:
    url = parse_database_url(
        "postgresql://u:fake@host.example.com/db?sslmode=verify-full&channel_binding=require"
    )

    assert dict(url.query) == {"sslmode": "verify-full", "channel_binding": "require"}


def test_direct_url_skips_the_pooler() -> None:
    raw_url = "postgresql://user:fake@ep-demo-pooler.region.example.com/db"

    assert parse_database_url(raw_url).host == "ep-demo-pooler.region.example.com"
    assert parse_database_url(raw_url, direct=True).host == "ep-demo.region.example.com"


@pytest.mark.parametrize("raw_url", ["", "hidden-value", "mysql://u:hidden-value@host/db"])
def test_bad_url_is_rejected_without_showing_it(raw_url: str) -> None:
    with pytest.raises(DatabaseNotConfigured) as error:
        parse_database_url(raw_url)

    assert "hidden-value" not in str(error.value)


def test_settings_hide_connection_strings() -> None:
    settings = Settings(
        _env_file=None, database_url="hidden-value", test_database_url="hidden-value"
    )

    assert "hidden-value" not in repr(settings)


def test_pool_logs_are_silenced_because_they_show_the_host() -> None:
    assert not logging.getLogger("sqlalchemy.pool.impl.AsyncAdaptedQueuePool").isEnabledFor(
        logging.CRITICAL
    )
