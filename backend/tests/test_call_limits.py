"""The daily limits on voice calls."""

import asyncio
from collections.abc import AsyncIterator
from datetime import datetime
from types import SimpleNamespace

import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.booking.service import CLINIC_TIMEZONE
from app.main import app
from app.models import CallCount
from app.voice import api
from app.voice.limits import DailyLimitReached, count_call
from tests.dashboard import make_client

pytestmark = [pytest.mark.db, pytest.mark.anyio]

Sessions = async_sessionmaker[AsyncSession]
LATE = datetime(2027, 1, 2, 23, 59, tzinfo=CLINIC_TIMEZONE)
AFTER_MIDNIGHT = datetime(2027, 1, 3, 0, 0, tzinfo=CLINIC_TIMEZONE)


async def call(
    sessions: Sessions, ip: str, *, per_visitor: int = 2, in_total: int = 20, now: datetime = LATE
) -> bool:
    async with sessions() as session:
        try:
            await count_call(session, ip, per_visitor=per_visitor, in_total=in_total, now=now)
        except DailyLimitReached:
            return False
    return True


async def saved(sessions: Sessions) -> dict[str, int]:
    async with sessions() as session:
        return {row.key: row.calls for row in await session.scalars(select(CallCount))}


async def test_two_calls_a_day_for_each_visitor(sessions: Sessions) -> None:
    assert [await call(sessions, "203.0.113.1") for _ in range(3)] == [True, True, False]
    assert await call(sessions, "203.0.113.2")

    counts = await saved(sessions)
    assert counts["all"] == 3  # The refused call is not counted
    assert not any("203.0.113" in key for key in counts)

    assert await call(sessions, "203.0.113.1", now=AFTER_MIDNIGHT)
    assert (await saved(sessions))["all"] == 1  # Yesterday's counts are gone


async def test_total_for_all_visitors(sessions: Sessions) -> None:
    results = [await call(sessions, f"203.0.113.{n}", in_total=2) for n in range(3)]

    assert results == [True, True, False]
    assert len(await saved(sessions)) == 3  # Nothing was saved for the refused visitor


async def test_calls_at_the_same_moment_cannot_pass_the_limit(sessions: Sessions) -> None:
    results = await asyncio.gather(*(call(sessions, "203.0.113.1") for _ in range(4)))

    assert sorted(results) == [False, False, True, True]


@pytest.fixture
async def started(sessions: Sessions, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator:
    """The real endpoint with a fake call manager. Holds its settings and the calls it starts."""
    settings = SimpleNamespace(
        sarvam_api_key=SecretStr("fake"),
        environment="production",
        voice_daily_calls_per_visitor=2,
        voice_daily_calls=20,
    )
    line = SimpleNamespace(settings=settings, calls=[], full=False)

    async def start(sdp: str, ip: str) -> str:
        if line.full:
            raise api.TooManyCalls
        line.calls.append(sdp)
        return "answer"

    line.start = start
    monkeypatch.setattr(api, "get_settings", lambda: settings)
    monkeypatch.setattr(api, "open_session", sessions)
    app.dependency_overrides[api.get_call_manager] = lambda: line
    yield line
    app.dependency_overrides.clear()


async def test_third_call_is_refused_before_it_costs_money(started: SimpleNamespace) -> None:
    async with make_client() as client:
        started.full = True
        busy = await client.post("/voice/calls", json={"sdp": "m=audio"})
        started.full = False
        answers = [await client.post("/voice/calls", json={"sdp": "m=audio"}) for _ in range(3)]

    assert busy.json()["error"] == "too_many_calls"
    assert [answer.status_code for answer in answers] == [200, 200, 429]
    assert "2 calls a day" in answers[2].json()["message"]
    assert len(started.calls) == 2


async def test_no_daily_limit_during_development(started: SimpleNamespace) -> None:
    started.settings.environment = "development"
    async with make_client() as client:
        answers = [await client.post("/voice/calls", json={"sdp": "m=audio"}) for _ in range(3)]

    assert [answer.status_code for answer in answers] == [200, 200, 200]
