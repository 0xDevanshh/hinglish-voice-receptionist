"""Timings for finding slow replies. They never contain SQL values or patient data."""

import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field


@dataclass
class DatabaseTimings:
    """What the database did during one tool call."""

    pool_ms: list[int] = field(default_factory=list)  # Getting a connection, in total
    connect_ms: list[int] = field(default_factory=list)  # Opening new connections
    query_ms: list[int] = field(default_factory=list)

    def __str__(self) -> str:
        return (
            f"db_pool_ms={_join(self.pool_ms)} db_connect_ms={_join(self.connect_ms)} "
            f"db_query_ms={_join(self.query_ms)}"
        )


_current: ContextVar[DatabaseTimings | None] = ContextVar("database_timings", default=None)


@contextmanager
def record_database() -> Iterator[DatabaseTimings]:
    timings = DatabaseTimings()
    token = _current.set(timings)
    try:
        yield timings
    finally:
        _current.reset(token)


def current_database_timings() -> DatabaseTimings:
    return _current.get() or DatabaseTimings()


def milliseconds_since(started: float) -> int:
    return round((time.perf_counter() - started) * 1000)


def _join(values: list[int]) -> str:
    return "+".join(map(str, values)) or "0"
