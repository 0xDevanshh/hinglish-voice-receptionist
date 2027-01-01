import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import time
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import URL, create_engine, delete, pool, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.config import get_settings
from app.database import build_engine
from app.models import Base, Doctor, DoctorSchedule
from tests.db_safety import UnsafeTestDatabase, get_safe_test_url


@pytest.fixture(scope="session")
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(scope="session")
def test_url() -> Iterator[URL]:
    """The only way tests get a database address. Stops everything if it is not safe.

    Each run uses its own temporary, empty schema, so runs cannot disturb each other.
    """
    try:
        url = get_safe_test_url(get_settings())
    except UnsafeTestDatabase as error:
        pytest.exit(f"Refusing to run database tests: {error}", returncode=1)

    schema = f"test_{uuid.uuid4().hex}"
    engine = create_engine(url, poolclass=pool.NullPool, hide_parameters=True)
    with engine.begin() as connection:
        connection.execute(text(f"CREATE SCHEMA {schema}"))
    yield url.update_query_dict({"options": f"-csearch_path={schema}"})
    with engine.begin() as connection:
        connection.execute(text(f"DROP SCHEMA {schema} CASCADE"))


@pytest.fixture(scope="session")
def alembic_config(test_url: URL) -> Config:
    config = Config(Path(__file__).parents[1] / "alembic.ini")
    config.attributes["database_url"] = test_url
    return config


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
