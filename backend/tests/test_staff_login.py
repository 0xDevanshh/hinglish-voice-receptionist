"""Logging in and out, with real sessions in the test database."""

import logging
from datetime import UTC, datetime, timedelta

import pytest
from httpx2 import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import get_settings
from app.models import StaffRole, StaffSession, StaffUser
from app.staff import accounts
from app.staff.accounts import AccountProblem
from app.staff.errors import LoginFailed
from app.staff.limits import ATTEMPTS_PER_EMAIL
from app.staff.login_api import get_login_limiter
from tests.dashboard import HEADERS, PASSWORD, add_user, log_in, make_client

pytestmark = [pytest.mark.anyio, pytest.mark.db]

EMAIL = "staff@clinic.test"
Sessions = async_sessionmaker[AsyncSession]


@pytest.fixture
async def client(api_database: None, sessions: Sessions) -> AsyncClient:
    await add_user(sessions, StaffRole.STAFF)
    async with make_client() as client:
        yield client


async def is_logged_in(client: AsyncClient) -> bool:
    status = (await client.get("/auth/me")).status_code
    assert status in (200, 401)
    return status == 200


async def count_sessions(sessions: Sessions) -> int:
    async with sessions() as session:
        return await session.scalar(select(func.count()).select_from(StaffSession))


async def test_login_and_logout(
    client: AsyncClient, sessions: Sessions, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    response = await log_in(client, "  Staff@Clinic.TEST ")

    assert response.json() == {"email": EMAIL, "role": "staff"}
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Path=/" in cookie
    me = await client.get("/auth/me")
    assert me.json() == {"email": EMAIL, "role": "staff"}
    assert me.headers["cache-control"] == "no-store"

    token = client.cookies["staff_session"]
    async with sessions() as session:
        stored = await session.scalar(select(StaffSession.token_hash))
        password_hash = await session.scalar(select(StaffUser.password_hash))
    assert token not in stored
    assert password_hash.startswith("$argon2id$")

    assert (await client.post("/auth/logout")).status_code == 204
    assert await count_sessions(sessions) == 0
    client.cookies.set("staff_session", token)  # A stolen copy is useless after logout
    assert not await is_logged_in(client)
    for secret in (EMAIL, PASSWORD, token):
        assert secret not in caplog.text


async def test_every_failed_login_looks_the_same(client: AsyncClient, sessions: Sessions) -> None:
    await add_user(sessions, StaffRole.STAFF, "inactive@clinic.test")
    async with sessions.begin() as session:
        await session.execute(
            update(StaffUser).where(StaffUser.email.startswith("inactive")).values(active=False)
        )

    answers = [
        await log_in(client, EMAIL, "wrong-password-1"),
        await log_in(client, "nobody@clinic.test"),
        await log_in(client, "inactive@clinic.test"),
    ]

    assert {answer.status_code for answer in answers} == {401}
    assert len({answer.text for answer in answers}) == 1
    assert not any("set-cookie" in answer.headers for answer in answers)


async def test_deactivating_a_user_ends_access(client: AsyncClient, sessions: Sessions) -> None:
    await log_in(client, EMAIL)
    async with sessions.begin() as session:
        await session.execute(update(StaffUser).values(active=False))

    assert not await is_logged_in(client)


async def test_sessions_expire(client: AsyncClient, sessions: Sessions) -> None:
    async with sessions() as session:
        _, token = await accounts.log_in(session, EMAIL, PASSWORD)
    now = datetime.now(UTC)

    async def found_after(minutes: float, *, active_use: bool = True) -> bool:
        async with sessions() as session:
            later = now + timedelta(minutes=minutes)
            return bool(await accounts.find_user(session, token, active_use=active_use, now=later))

    assert await found_after(50, active_use=False)  # An automatic refresh does not count
    assert not await found_after(61)
    assert await found_after(50)
    assert await found_after(100)
    for minutes in range(150, 480, 50):
        assert await found_after(minutes)
    assert not await found_after(481)  # Even a busy session ends after 8 hours


async def test_too_many_attempts(client: AsyncClient) -> None:
    for _ in range(ATTEMPTS_PER_EMAIL):
        assert (await log_in(client, EMAIL, "wrong-password-1")).status_code == 401

    blocked = await log_in(client, EMAIL)  # Even the right password has to wait

    assert blocked.status_code == 429
    assert 0 < int(blocked.headers["retry-after"]) <= 15 * 60
    assert (await log_in(client, "nobody@clinic.test")).status_code == 401
    get_login_limiter.cache_clear()
    assert (await log_in(client, EMAIL)).status_code == 200


async def test_reset_password_logs_out_everywhere(client: AsyncClient, sessions: Sessions) -> None:
    await add_user(sessions, StaffRole.VIEWER)
    async with make_client() as other_browser, make_client() as other_user:
        for browser, email in [
            (client, EMAIL),
            (other_browser, EMAIL),
            (other_user, "viewer@clinic.test"),
        ]:
            assert (await log_in(browser, email)).status_code == 200

        async with sessions() as session:
            assert await accounts.reset_password(session, "STAFF@clinic.test", "a-new-one-777") == 2

        assert not await is_logged_in(client)
        assert not await is_logged_in(other_browser)
        assert await is_logged_in(other_user)
    assert (await log_in(client, EMAIL)).status_code == 401
    assert (await log_in(client, EMAIL, "a-new-one-777")).status_code == 200


async def test_reset_during_a_login_wins(
    client: AsyncClient, sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    real_verify = accounts.verify_password

    async def verify_then_reset(*args: str) -> tuple[bool, str | None]:
        result = await real_verify(*args)
        async with sessions() as session:
            await accounts.reset_password(session, EMAIL, "a-new-one-777")
        return result

    monkeypatch.setattr(accounts, "verify_password", verify_then_reset)
    async with sessions() as session:
        with pytest.raises(LoginFailed):
            await accounts.log_in(session, EMAIL, PASSWORD)
    assert await count_sessions(sessions) == 0


async def test_emails_are_unique_without_case(client: AsyncClient, sessions: Sessions) -> None:
    with pytest.raises(AccountProblem, match="already"):
        await add_user(sessions, StaffRole.VIEWER, "STAFF@Clinic.test")


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://evil.example"},
        {"Origin": "null"},
        {"Origin": ""},
        {"X-Dashboard-Request": None},
    ],
)
async def test_requests_from_other_websites_are_rejected(
    client: AsyncClient, sessions: Sessions, headers: dict[str, str | None]
) -> None:
    await log_in(client, EMAIL)
    sent = {name: value for name, value in (HEADERS | headers).items() if value is not None}
    client.headers = sent

    for path in ("/auth/login", "/auth/logout", "/appointments", "/appointments/search"):
        response = await client.post(path, json={"email": EMAIL, "password": PASSWORD})
        assert (response.status_code, response.json()["error"]) == (403, "cross_site_request")
    assert await count_sessions(sessions) == 1


async def test_cookie_is_secure_in_production(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "environment", "production")

    cookie = (await log_in(client, EMAIL)).headers["set-cookie"]

    assert cookie.startswith("__Host-staff_session=")
    assert "Secure" in cookie and "Domain" not in cookie


async def test_demo_login_is_only_a_viewer(client: AsyncClient, sessions: Sessions) -> None:
    async with sessions() as session:
        await accounts.create_demo_viewer(session)
    body = {"email": accounts.DEMO_EMAIL, "password": accounts.DEMO_PASSWORD}
    response = await client.post("/auth/login", json=body, headers=HEADERS)
    assert response.status_code == 200
    assert response.json()["role"] == "viewer"
    response = await client.post("/appointments/1/cancel", headers=HEADERS)
    assert response.status_code == 403
