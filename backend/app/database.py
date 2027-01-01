"""Database connection setup for Neon PostgreSQL."""

import logging
import time
from collections.abc import AsyncIterator
from functools import lru_cache
from typing import Any

from sqlalchemy import URL, AsyncAdaptedQueuePool, PoolProxiedConnection, event, make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

from app.config import get_settings
from app.timing import current_database_timings, milliseconds_since

# SQLAlchemy's pool logs include the database host and user when a connection fails.
# The error itself is still raised, and the API logs its type.
logging.getLogger("sqlalchemy.pool").setLevel(logging.CRITICAL + 1)

# This limit applies to each address in turn, and Neon has three. At 10 seconds, two dead
# addresses were enough to make a patient wait 20 seconds.
CONNECT_TIMEOUT_SECONDS = 3
POOL_TIMEOUT_SECONDS = 5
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


class TimedPool(AsyncAdaptedQueuePool):
    """Records how long it takes to get a connection, including waiting and testing it."""

    def connect(self) -> PoolProxiedConnection:
        started = time.perf_counter()
        try:
            return super().connect()
        finally:
            current_database_timings().pool_ms.append(milliseconds_since(started))


def build_engine(url: URL) -> AsyncEngine:
    engine = create_async_engine(
        url,
        poolclass=TimedPool,
        # Neon closes connections when it pauses. Test each one before using it. This
        # never re-runs a statement, so it cannot book twice.
        pool_pre_ping=True,
        pool_timeout=POOL_TIMEOUT_SECONDS,
        # Prepared statements are turned off because Neon's pooler shares connections.
        connect_args={"connect_timeout": CONNECT_TIMEOUT_SECONDS, "prepare_threshold": None},
        # Keep patient names and phone numbers out of error messages.
        hide_parameters=True,
    )
    _record_timings(engine)
    return engine


def _record_timings(engine: AsyncEngine) -> None:
    @event.listens_for(engine.sync_engine, "do_connect")
    def connect(dialect: Any, _: Any, args: Any, options: Any) -> Any:
        started = time.perf_counter()
        try:
            return dialect.connect(*args, **options)
        finally:
            current_database_timings().connect_ms.append(milliseconds_since(started))

    @event.listens_for(engine.sync_engine, "before_cursor_execute")
    def before_query(_: Any, __: Any, ___: Any, ____: Any, context: Any, _____: Any) -> None:
        context.query_started = time.perf_counter()

    @event.listens_for(engine.sync_engine, "after_cursor_execute")
    def after_query(_: Any, __: Any, ___: Any, ____: Any, context: Any, _____: Any) -> None:
        current_database_timings().query_ms.append(milliseconds_since(context.query_started))


@lru_cache
def get_engine() -> AsyncEngine:
    return build_engine(parse_database_url(get_settings().database_url.get_secret_value()))


def open_session() -> AsyncSession:
    return AsyncSession(get_engine(), expire_on_commit=False)


def open_read_session() -> AsyncSession:
    """For lookups only. Each query is its own transaction, which saves two round trips."""
    engine = get_engine().execution_options(isolation_level="AUTOCOMMIT")
    return AsyncSession(engine, expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with open_session() as session:
        yield session


async def get_read_session() -> AsyncIterator[AsyncSession]:
    async with open_read_session() as session:
        yield session


async def close_engine() -> None:
    """Close pooled connections, if any were opened."""
    if get_engine.cache_info().currsize:
        await get_engine().dispose()
        get_engine.cache_clear()
