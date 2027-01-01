"""Database connection setup for Neon PostgreSQL."""

import logging
from collections.abc import AsyncIterator
from functools import lru_cache

from sqlalchemy import URL, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import get_settings

# SQLAlchemy's pool logs include the database host and user when a connection fails.
# The error itself is still raised, and the API logs its type.
logging.getLogger("sqlalchemy.pool").setLevel(logging.CRITICAL + 1)

CONNECT_TIMEOUT_SECONDS = 10
SECURE_SSL_MODES = {"require", "verify-ca", "verify-full"}


class DatabaseNotConfigured(Exception):
    """The connection string is missing or cannot be read. Never includes its value."""


def parse_database_url(raw_url: str, *, direct: bool = False) -> URL:
    """Turn a normal postgresql:// string into a SQLAlchemy URL that always uses SSL.

    With direct=True, skip Neon's connection pooler, as Neon recommends for migrations.
    """
    if not raw_url:
        raise DatabaseNotConfigured("The database connection string is not set")
    try:
        url = make_url(raw_url)
    except (ArgumentError, ValueError):
        raise DatabaseNotConfigured("The database connection string is not valid") from None
    if url.get_backend_name() not in {"postgresql", "postgres"} or not url.host:
        raise DatabaseNotConfigured("The database connection string is not a PostgreSQL URL")

    url = url.set(drivername="postgresql+psycopg")
    if url.query.get("sslmode") not in SECURE_SSL_MODES:
        url = url.update_query_dict({"sslmode": "require"})
    if direct:
        url = url.set(host=direct_host(url.host))
    return url


def direct_host(host: str) -> str:
    """Neon's pooled host is the direct host with "-pooler" added to the first part."""
    endpoint, dot, rest = host.lower().partition(".")
    return endpoint.removesuffix("-pooler") + dot + rest


def build_engine(url: URL) -> AsyncEngine:
    return create_async_engine(
        url,
        # Neon closes connections when it pauses. Test each one before using it, and
        # replace old ones. This never re-runs a statement, so it cannot book twice.
        pool_pre_ping=True,
        pool_recycle=240,
        pool_timeout=CONNECT_TIMEOUT_SECONDS,
        # Prepared statements are turned off because Neon's pooler shares connections.
        connect_args={"connect_timeout": CONNECT_TIMEOUT_SECONDS, "prepare_threshold": None},
        # Keep patient names and phone numbers out of error messages.
        hide_parameters=True,
    )


@lru_cache
def get_engine() -> AsyncEngine:
    return build_engine(parse_database_url(get_settings().database_url.get_secret_value()))


async def get_session() -> AsyncIterator[AsyncSession]:
    session_factory = async_sessionmaker(get_engine(), expire_on_commit=False)
    async with session_factory() as session:
        yield session


async def close_engine() -> None:
    """Close pooled connections, if any were opened."""
    if get_engine.cache_info().currsize:
        await get_engine().dispose()
        get_engine.cache_clear()
