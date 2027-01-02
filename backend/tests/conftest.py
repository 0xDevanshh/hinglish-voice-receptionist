import os
from collections.abc import AsyncIterator, Iterator
from datetime import time

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import URL, delete
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

os.environ["PIN_SECRET"] = "made-up-and-only-for-these-tests-1234"  # Never the real one

from app.config import get_settings
from app.database import build_engine, get_read_session, get_session
from app.main import app
from app.models import Base, Doctor, DoctorSchedule
from app.redaction import redact
from app.staff.login_api import get_login_limiter
from tests.db_safety import UnsafeTestDatabase, make_alembic_config, temporary_schema


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport() -> Iterator[None]:
    """A failed test must not print connection details."""
    report = yield
    if report.longrepr and (safe := redact(str(report.longrepr))) != str(report.longrepr):
        report.longrepr = safe
    report.sections = [(name, redact(text)) for name, text in report.sections]
    return report


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(scope="session")
def test_url() -> Iterator[URL]:
    """The only way tests get a database address. Stops everything if it is not safe."""
    try:
        with temporary_schema(get_settings()) as url:
            yield url
    except UnsafeTestDatabase as error:
        pytest.exit(f"Refusing to run database tests: {error}", returncode=1)


@pytest.fixture(scope="session")
def alembic_config(test_url: URL) -> Config:
    return make_alembic_config(test_url)


@pytest.fixture(scope="session")
def migrated_database(test_url: URL, alembic_config: Config) -> URL:
    """Build the empty schema using the real migrations."""
    command.upgrade(alembic_config, "head")
    return test_url


@pytest.fixture(scope="session")
async def engine(migrated_database: URL) -> AsyncIterator[AsyncEngine]:
    engine = build_engine(migrated_database)
    yield engine
    await engine.dispose()


@pytest.fixture
async def sessions(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Make sessions for an empty test database. Each open session has its own connection."""
    async with engine.begin() as connection:
        # Much faster than TRUNCATE for a few rows. Children go before their parents.
        for table in reversed(Base.metadata.sorted_tables):
            await connection.execute(delete(table))
    return async_sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
async def session(sessions: async_sessionmaker[AsyncSession]) -> AsyncIterator[AsyncSession]:
    async with sessions() as session:
        yield session


@pytest.fixture
async def doctor(sessions: async_sessionmaker[AsyncSession]) -> Doctor:
    """Works every day, 10:00-12:00 and 14:00-15:00."""
    async with sessions.begin() as session:
        doctor = Doctor(name="Dr. Test", speciality="Testing", active=True)
        session.add(doctor)
        await session.flush()
        session.add_all(
            DoctorSchedule(doctor_id=doctor.id, weekday=weekday, start_time=start, end_time=end)
            for weekday in range(7)
            for start, end in [(time(10), time(12)), (time(14), time(15))]
        )
    return doctor


@pytest.fixture
def api_database(sessions: async_sessionmaker[AsyncSession]) -> Iterator[None]:
    """Make the API use the test database, and forget earlier login attempts."""

    async def open_test_session() -> AsyncIterator[AsyncSession]:
        async with sessions() as session:
            yield session

    get_login_limiter.cache_clear()
    app.dependency_overrides[get_session] = open_test_session
    app.dependency_overrides[get_read_session] = open_test_session
    yield
    app.dependency_overrides.clear()
