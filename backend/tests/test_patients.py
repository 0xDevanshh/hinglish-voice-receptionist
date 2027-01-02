"""Patients with a number and PIN: first bookings, logins, limits, and who can see what."""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from httpx2 import ASGITransport, AsyncClient, Response
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.conversation import Conversation
from app.agent.receptionist import Receptionist
from app.booking import service
from app.booking.service import CLINIC_TIMEZONE, Actor, StaffAccess
from app.llm.base import LLMReply
from app.main import app
from app.models import (
    Appointment,
    AppointmentEvent,
    AppointmentSource,
    Base,
    Doctor,
    Patient,
    PatientSession,
    StaffRole,
)
from app.patients import pins
from app.staff.errors import PatientLoginFailed, TooManyLogins
from tests.dashboard import HEADERS, add_user, log_in, make_client
from tests.fake_llm import FakeLLM, call, say

pytestmark = [pytest.mark.anyio, pytest.mark.db]

Sessions = async_sessionmaker[AsyncSession]
ASHA, RAVI = "9876543210", "9000000002"
PIN, OTHER_PIN = "4241", "5263"
CONFIRM = call("confirm_pending_action")
NOTHING = {"upcoming": [], "past": [], "cancelled": []}


@pytest.fixture
async def browser(api_database: None) -> AsyncIterator[AsyncClient]:
    async with make_client() as client:
        yield client


@pytest.fixture
async def other_browser(api_database: None) -> AsyncIterator[AsyncClient]:
    async with make_client() as client:
        yield client


def tomorrow(hour: int = 10) -> datetime:
    day = datetime.now(CLINIC_TIMEZONE) + timedelta(days=1)
    return day.replace(hour=hour, minute=0, second=0, microsecond=0)


class VoiceCall:
    """A call with the real agent, booking rules and PIN checks. Only the model is fake."""

    def __init__(self, sessions: Sessions, doctor: Doctor, ip: str = "203.0.113.5") -> None:
        self.llm = FakeLLM()
        self.doctor = doctor
        self.conversation = Conversation(spoken=True, caller_ip=ip)
        self._agent = Receptionist(self.llm, sessions)

    async def say(self, words: str, *steps: object) -> str:
        self.llm.add(*steps)
        reply = await self._agent.reply(self.conversation, words)
        assert not self.llm.steps, "The agent did not use every step"
        return reply

    async def ask_to_book(self, phone: str = ASHA, hour: int = 10, name: str = "Asha") -> str:
        return await self.say(f"Kal {hour} baje, {phone}", self.prepare(phone, hour, name))

    def prepare(self, phone: str, hour: int, name: str) -> LLMReply:
        return call(
            "prepare_booking",
            doctor_id=self.doctor.id,
            date=f"{tomorrow():%Y-%m-%d}",
            time=f"{hour}:00",
            patient_name=name,
            patient_phone=phone,
        )

    async def give_pin(self, pin: str, *steps: object) -> str:
        await self.say(pin)
        return await self.say("Haan", *steps)

    async def book(self, phone: str = ASHA, pin: str = PIN, hour: int = 10) -> str:
        await self.ask_to_book(phone, hour)
        await self.give_pin(pin)
        return await self.say("Haan", CONFIRM)


async def patient_log_in(client: AsyncClient, phone: str = ASHA, pin: str = PIN) -> Response:
    return await client.post("/patient/auth/login", json={"phone": phone, "pin": pin})


async def mine(client: AsyncClient) -> dict[str, list]:
    response = await client.get("/patient/appointments")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    return response.json()


async def count(sessions: Sessions, table: type[Base]) -> int:
    async with sessions() as session:
        return await session.scalar(select(func.count()).select_from(table))


# Booking with a PIN


async def test_new_patient_and_booking_are_saved_together(
    browser: AsyncClient,
    other_browser: AsyncClient,
    sessions: Sessions,
    doctor: Doctor,
    caplog: pytest.LogCaptureFixture,
) -> None:
    phone_call = VoiceCall(sessions, doctor)
    assert "PIN" in await phone_call.ask_to_book()
    assert "98765 43210" in await phone_call.give_pin(PIN)
    assert await count(sessions, Patient) == 0  # Nothing is saved before the last yes
    await phone_call.say("Haan", CONFIRM)

    for client in (browser, other_browser):
        response = await patient_log_in(client, "+91 98765 43210")
        assert (response.status_code, response.json()) == (200, {"phone": f"+91{ASHA}"})
        cookie = response.headers["set-cookie"]
        assert "HttpOnly" in cookie and "SameSite=lax" in cookie
        [item] = (await mine(client))["upcoming"]
        assert (item["doctor_name"], item["status"]) == ("Dr. Test", "booked")
        assert (item["patient_name"], item["patient_phone"]) == ("Asha", f"+91{ASHA}")
        assert datetime.fromisoformat(item["start_time"]) == tomorrow()

    async with sessions() as session:
        pin_hash = await session.scalar(select(Patient.pin_hash))
        assert pin_hash.startswith("$argon2id$")
        for table in Base.metadata.sorted_tables:
            rows = await session.scalars(text(f"SELECT t::text FROM {table.name} t"))
            words = str([row.replace(ASHA, "").replace(pin_hash, "") for row in rows])
            assert f"({PIN}" not in words and f",{PIN}" not in words, table.name
    for hidden in (PIN, ASHA, browser.cookies["patient_session"]):
        assert hidden not in caplog.text


async def test_returning_patient_needs_the_same_pin(sessions: Sessions, doctor: Doctor) -> None:
    await VoiceCall(sessions, doctor).book()

    again = VoiceCall(sessions, doctor)
    await again.ask_to_book(hour=11)
    assert "सही नहीं" in await again.give_pin(OTHER_PIN)
    assert again.conversation.pending is None
    assert await count(sessions, Appointment) == 1
    await again.give_pin(PIN)
    await again.say("Haan", CONFIRM)
    # The same call can go on without the PIN, and for a family member too.
    assert "Sunita" in await again.ask_to_book(hour=14, name="Sunita")
    await again.say("Haan", CONFIRM)

    async with sessions() as session:
        owners = list(await session.scalars(select(Appointment.patient_id)))
    assert len(owners) == 3 and len(set(owners)) == 1
    assert await count(sessions, Patient) == 1


async def test_two_patients_may_choose_the_same_pin(
    browser: AsyncClient, other_browser: AsyncClient, sessions: Sessions, doctor: Doctor
) -> None:
    replies = [
        await VoiceCall(sessions, doctor).book(phone, hour=hour)
        for phone, hour in ((ASHA, 10), (RAVI, 11))
    ]

    assert all("बुक हो गई" in reply for reply in replies)
    async with sessions() as session:
        assert len(set(await session.scalars(select(Patient.pin_hash)))) == 2
    for client, phone in ((browser, ASHA), (other_browser, RAVI)):
        await patient_log_in(client, phone)
        [item] = (await mine(client))["upcoming"]
        assert item["patient_phone"] == f"+91{phone}"


async def test_taken_slot_leaves_no_patient_behind(sessions: Sessions, doctor: Doctor) -> None:
    late = VoiceCall(sessions, doctor)
    await late.ask_to_book(RAVI)
    await late.give_pin(OTHER_PIN)
    await VoiceCall(sessions, doctor).book(ASHA)

    await late.say("Haan", CONFIRM, say("वह slot चला गया"))

    assert late.llm.last_result()["error"] == "slot_unavailable"
    async with sessions() as session:
        assert list(await session.scalars(select(Patient.phone))) == [f"+91{ASHA}"]


async def test_two_calls_creating_the_same_number_at_once(
    sessions: Sessions, doctor: Doctor
) -> None:
    """Both were told that the number is new. Only one may create it, and with its own PIN."""
    calls = [VoiceCall(sessions, doctor), VoiceCall(sessions, doctor)]
    for phone_call, pin, hour in zip(calls, (PIN, OTHER_PIN), (10, 11), strict=True):
        await phone_call.ask_to_book(hour=hour)
        await phone_call.give_pin(pin)

    replies = await asyncio.gather(*(phone_call.say("Haan", CONFIRM) for phone_call in calls))

    assert sum("बुक हो गई" in reply for reply in replies) == 1
    assert (await count(sessions, Patient), await count(sessions, Appointment)) == (1, 1)
    loser = next(c for c in calls if c.conversation.pin_step)
    own, right = (PIN, OTHER_PIN) if loser is calls[0] else (OTHER_PIN, PIN)
    assert "सही नहीं" in await loser.give_pin(own)
    await loser.give_pin(right)
    assert "बुक हो गई" in await loser.say("Haan", CONFIRM)
    assert (await count(sessions, Patient), await count(sessions, Appointment)) == (1, 2)


# Whose appointment it is


async def test_find_move_and_cancel_need_the_pin(sessions: Sessions, doctor: Doctor) -> None:
    await VoiceCall(sessions, doctor).book()
    find = call("find_appointments", patient_phone=ASHA)
    move = {"new_date": f"{tomorrow():%Y-%m-%d}", "new_time": "14:00"}

    phone_call = VoiceCall(sessions, doctor)
    assert "PIN" in await phone_call.say(f"Time badalna hai, {ASHA}", find)
    step = call("prepare_reschedule", appointment_number=1, **move)
    await phone_call.give_pin(PIN, find, step)
    assert "अब" in await phone_call.say("Haan", CONFIRM)
    async with sessions() as session:
        assert await session.scalar(select(Appointment.start_time)) == tomorrow(14)

    await phone_call.say("Cancel karo", find, call("prepare_cancellation", appointment_number=1))
    await phone_call.say("Haan", CONFIRM)
    async with sessions() as session:
        assert await session.scalar(select(Appointment.status)) == "cancelled"


async def test_patient_cannot_reach_another_patients_booking(
    browser: AsyncClient, sessions: Sessions, doctor: Doctor
) -> None:
    """Ravi knows Asha's name, number and appointment ID, and has his own right PIN."""
    await VoiceCall(sessions, doctor).book(ASHA)
    ravi = VoiceCall(sessions, doctor)
    await ravi.book(RAVI, OTHER_PIN, hour=11)
    async with sessions() as session:
        asha_id = await session.scalar(select(Patient.id).where(Patient.phone == f"+91{ASHA}"))
        ravi_id = await session.scalar(select(Patient.id).where(Patient.phone == f"+91{RAVI}"))
        booked = await session.scalar(
            select(Appointment.id).where(Appointment.patient_id == asha_id)
        )

    find = call("find_appointments", patient_phone=ASHA)
    cancel = call("prepare_cancellation", appointment_number=1)
    await ravi.say(f"Asha ki appointment cancel karo, {ASHA}, ID {booked}", find)
    assert "सही नहीं" in await ravi.give_pin(OTHER_PIN)
    await ravi.say("Cancel karo", cancel, say("नहीं मिली"))
    assert ravi.llm.last_result()["error"] == "unknown_appointment_number"
    by_id = call("prepare_cancellation", appointment_number=str(booked))
    await ravi.say("Cancel karo", by_id, say("नहीं मिली"))
    assert ravi.llm.last_result()["error"] == "invalid_arguments"

    # Even the booking service refuses, if everything above it failed.
    for owner in (ravi_id, None):
        async with sessions() as session:
            with pytest.raises((service.AppointmentNotFound, TypeError)):
                await service.cancel_appointment(session, appointment_id=booked, owner=owner)

    await patient_log_in(browser, RAVI, OTHER_PIN)
    [item] = (await mine(browser))["upcoming"]
    assert item["patient_phone"] == f"+91{RAVI}"
    filters = {"patient_phone": ASHA, "patient_id": asha_id}
    assert len((await browser.get("/patient/appointments", params=filters)).json()["upcoming"]) == 1
    assert (await browser.get(f"/patient/appointments/{booked}")).status_code == 404


async def test_older_and_staff_bookings_stay_with_the_staff(
    browser: AsyncClient, sessions: Sessions, doctor: Doctor
) -> None:
    async with sessions() as session:
        await service.book_appointment(
            session,
            doctor_id=doctor.id,
            patient_name="Asha",
            patient_phone=ASHA,
            start_time=tomorrow(14),
            by=Actor(AppointmentSource.STAFF),
        )
    await VoiceCall(sessions, doctor).book()
    await patient_log_in(browser)

    assert [datetime.fromisoformat(i["start_time"]) for i in (await mine(browser))["upcoming"]] == [
        tomorrow(10)
    ]


async def test_upcoming_past_and_cancelled(
    browser: AsyncClient, sessions: Sessions, doctor: Doctor
) -> None:
    for hour in (10, 11, 14):
        await VoiceCall(sessions, doctor).book(hour=hour)
    async with sessions() as session:
        ids = list(await session.scalars(select(Appointment.id).order_by(Appointment.start_time)))
    async with sessions() as session:
        await service.cancel_appointment(session, appointment_id=ids[1], owner=StaffAccess.ALL)
    async with sessions.begin() as session:
        past = tomorrow(14) - timedelta(days=7)
        await session.execute(
            update(Appointment).where(Appointment.id == ids[2]).values(start_time=past)
        )
    await patient_log_in(browser)

    found = await mine(browser)

    hours = {
        name: [datetime.fromisoformat(item["start_time"]).hour for item in items]
        for name, items in found.items()
    }
    assert hours == {"upcoming": [10], "past": [14], "cancelled": [11]}


# Wrong PINs


async def test_wrong_number_and_wrong_pin_look_the_same(
    browser: AsyncClient, sessions: Sessions, doctor: Doctor
) -> None:
    await VoiceCall(sessions, doctor).book()

    wrong = [
        await patient_log_in(browser, ASHA, OTHER_PIN),
        await patient_log_in(browser, RAVI, PIN),
        await patient_log_in(browser, "12", PIN),
        await patient_log_in(browser, ASHA, "42"),
        await patient_log_in(browser, ASHA, "४२४१"),
    ]
    assert {(r.status_code, r.text) for r in wrong} == {(401, wrong[0].text)}
    assert wrong[0].json()["message"] == "The mobile number or PIN is not correct."
    assert not browser.cookies
    for body in ({"phone": ASHA}, {"phone": ASHA, "pin": PIN, "role": "staff"}):
        refused = await browser.post("/patient/auth/login", json=body)
        assert refused.status_code == 422 and PIN not in refused.text


async def test_voice_and_website_share_one_lock(
    browser: AsyncClient, sessions: Sessions, doctor: Doctor
) -> None:
    await VoiceCall(sessions, doctor).book()
    for _ in range(2):
        assert (await patient_log_in(browser, ASHA, OTHER_PIN)).status_code == 401
    phone_call = VoiceCall(sessions, doctor)
    await phone_call.ask_to_book(hour=11)
    for _ in range(3):
        assert "सही नहीं" in await phone_call.give_pin(OTHER_PIN)

    # Locked everywhere, even with the right PIN.
    assert "15 minute" in await phone_call.give_pin(PIN)
    assert phone_call.conversation.patient is phone_call.conversation.pin_step is None
    locked = await patient_log_in(browser)
    assert (locked.status_code, locked.json()["error"]) == (429, "too_many_logins")
    assert 800 < int(locked.headers["retry-after"]) <= 901


async def try_pin(
    sessions: Sessions, pin: str, now: datetime, phone: str = ASHA, ip: str = "203.0.113.5"
) -> str:
    async with sessions() as session:
        try:
            await pins.check_pin(session, f"+91{phone}", pin, ip=ip, now=now)
        except PatientLoginFailed:
            return "wrong"
        except TooManyLogins:
            return "locked"
        return "ok"


async def test_lock_ends_after_15_minutes_and_a_right_pin_resets_it(
    sessions: Sessions, doctor: Doctor
) -> None:
    await VoiceCall(sessions, doctor).book()
    now = datetime.now(UTC)
    assert [await try_pin(sessions, OTHER_PIN, now) for _ in range(4)] == ["wrong"] * 4
    assert await try_pin(sessions, PIN, now) == "ok"  # The fifth try, and the count starts again
    assert [await try_pin(sessions, OTHER_PIN, now) for _ in range(6)] == ["wrong"] * 5 + ["locked"]
    almost, after = now + timedelta(minutes=14, seconds=59), now + timedelta(minutes=15, seconds=1)
    assert await try_pin(sessions, PIN, almost) == "locked"
    assert await try_pin(sessions, OTHER_PIN, after) == "wrong"
    assert await try_pin(sessions, PIN, after) == "ok"


async def test_unknown_numbers_are_locked_in_the_same_way(sessions: Sessions) -> None:
    now = datetime.now(UTC)
    tries = [await try_pin(sessions, PIN, now, RAVI) for _ in range(6)]
    assert tries == ["wrong"] * 5 + ["locked"]


async def test_many_tries_at_once_get_no_extra_guesses(sessions: Sessions, doctor: Doctor) -> None:
    await VoiceCall(sessions, doctor).book()
    now = datetime.now(UTC)
    tries = await asyncio.gather(*(try_pin(sessions, OTHER_PIN, now) for _ in range(9)))
    assert sorted(tries) == ["locked"] * 4 + ["wrong"] * 5


async def test_tries_are_limited_for_each_address(sessions: Sessions) -> None:
    now = datetime.now(UTC)

    async def guess(number: int, ip: str) -> str:
        return await try_pin(sessions, PIN, now, f"90000001{number:02}", ip)

    tries = [await guess(number, "2001:db8::1") for number in range(pins.TRIES_PER_IP)]
    assert set(tries) == {"wrong"}
    assert await guess(50, "2001:db8::2") == "locked"  # The same home network
    assert await guess(51, "2001:db8:1::1") == "wrong"
    async with sessions() as session:
        rows = str((await session.execute(text("SELECT * FROM pin_attempts"))).all())
    assert "90000001" not in rows and "2001" not in rows


async def test_website_uses_the_address_of_the_request(
    api_database: None, sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pins, "TRIES_PER_IP", 2)
    statuses = []
    for ip in ("203.0.113.7", "203.0.113.7", "203.0.113.7", "203.0.113.8"):
        transport = ASGITransport(app=app, client=(ip, 1))
        async with AsyncClient(
            transport=transport, base_url="http://test", headers=HEADERS
        ) as client:
            statuses.append((await patient_log_in(client, RAVI)).status_code)
    assert statuses == [401, 401, 429, 401]


# Logins


async def test_logout_expiry_and_csrf(
    browser: AsyncClient, sessions: Sessions, doctor: Doctor
) -> None:
    await VoiceCall(sessions, doctor).book()
    await patient_log_in(browser)
    token = browser.cookies["patient_session"]
    async with sessions() as session:
        assert await session.scalar(select(PatientSession.token_hash)) != token
    assert (await browser.post("/patient/auth/logout")).status_code == 204
    browser.cookies.set("patient_session", token)
    assert (await browser.get("/patient/auth/me")).status_code == 401

    browser.cookies.clear()
    await patient_log_in(browser)
    async with sessions.begin() as session:
        past = datetime.now(UTC) - timedelta(seconds=1)
        await session.execute(update(PatientSession).values(expires_at=past))
    assert (await browser.get("/patient/appointments")).status_code == 401

    browser.headers = HEADERS | {"Origin": "https://evil.example"}
    for path in ("/patient/auth/login", "/patient/auth/logout", "/voice/calls"):
        response = await browser.post(path, json={"phone": ASHA, "pin": PIN})
        assert (response.status_code, response.json()["error"]) == (403, "cross_site_request")


async def test_patients_and_staff_cannot_use_each_others_pages(
    browser: AsyncClient, other_browser: AsyncClient, sessions: Sessions, doctor: Doctor
) -> None:
    await VoiceCall(sessions, doctor).book()
    await patient_log_in(browser)
    await log_in(other_browser, (await add_user(sessions, StaffRole.STAFF)).email)
    checked = 0
    for path, item in app.openapi()["paths"].items():
        if path.startswith(("/patient", "/public", "/health", "/voice", "/auth/log")):
            continue
        url = path.replace("{doctor_id}", "1").replace("{appointment_id}", "0" * 32)
        for method in item:
            body = {"json": {}} if method == "post" else {}
            response = await browser.request(method, url, **body)
            assert (path, response.status_code) == (path, 401)
            checked += 1
    assert checked == 12
    for path in ("/patient/auth/me", "/patient/appointments"):
        assert (await other_browser.get(path)).status_code == 401
    # A cookie of one kind does not work in place of the other.
    staff, patient = other_browser.cookies["staff_session"], browser.cookies["patient_session"]
    browser.cookies.clear()
    other_browser.cookies.clear()
    browser.cookies.set("patient_session", staff)
    other_browser.cookies.set("staff_session", patient)
    assert (await browser.get("/patient/appointments")).status_code == 401
    assert (await other_browser.get("/dashboard/summary")).status_code == 401


# A forgotten PIN


async def test_staff_reset_a_forgotten_pin(
    browser: AsyncClient,
    other_browser: AsyncClient,
    sessions: Sessions,
    doctor: Doctor,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await VoiceCall(sessions, doctor).book()
    await patient_log_in(browser)
    now = datetime.now(UTC)
    for _ in range(5):
        await try_pin(sessions, OTHER_PIN, now)
    staff = await add_user(sessions, StaffRole.STAFF)
    await log_in(other_browser, staff.email)
    day = {"day": f"{tomorrow():%Y-%m-%d}"}
    [shown] = (await other_browser.get("/appointments", params=day)).json()["items"]
    assert shown["can_reset_pin"] is True

    response = await other_browser.post(f"/appointments/{shown['id']}/reset-pin")

    new_pin = response.json()["pin"]
    assert pins.is_pin(new_pin) and not pins.is_weak(new_pin)
    assert response.headers["cache-control"] == "no-store"
    assert (await browser.get("/patient/auth/me")).status_code == 401  # Logged out
    if new_pin != PIN:
        assert (await patient_log_in(browser, ASHA, PIN)).status_code == 401
    assert (await patient_log_in(browser, ASHA, new_pin)).status_code == 200  # And unlocked
    activity = (await other_browser.get("/dashboard/activity")).json()["items"]
    assert (activity[0]["action"], activity[0]["staff_email"]) == ("pin_reset", staff.email)
    async with sessions() as session:
        event = await session.scalar(
            select(AppointmentEvent).where(AppointmentEvent.action == "pin_reset")
        )
    assert event.staff_user_id == staff.id
    assert "pin=" not in caplog.text and f" {new_pin}" not in caplog.text


async def test_who_cannot_reset_a_pin(
    browser: AsyncClient, sessions: Sessions, doctor: Doctor
) -> None:
    await VoiceCall(sessions, doctor).book()
    async with sessions() as session:
        booked = await session.scalar(select(Appointment.id))
        pin_hash = await session.scalar(select(Patient.pin_hash))
    url = f"/appointments/{booked}/reset-pin"
    assert (await browser.post(url)).status_code == 401
    await patient_log_in(browser)
    assert (await browser.post(url)).status_code == 401
    await log_in(browser, (await add_user(sessions, StaffRole.VIEWER)).email)
    assert (await browser.post(url)).status_code == 403
    day = {"day": f"{tomorrow():%Y-%m-%d}"}
    [shown] = (await browser.get("/appointments", params=day)).json()["items"]
    assert shown["can_reset_pin"] is False
    async with sessions() as session:
        assert await session.scalar(select(Patient.pin_hash)) == pin_hash

    # A booking without a patient has no PIN to reset.
    await log_in(browser, (await add_user(sessions, StaffRole.STAFF)).email)
    made = await browser.post(
        "/appointments",
        json={
            "doctor_id": doctor.id,
            "patient_name": "Walk In",
            "patient_phone": RAVI,
            "start_time": tomorrow(14).isoformat(),
        },
    )
    assert made.json()["can_reset_pin"] is False
    response = await browser.post(f"/appointments/{made.json()['id']}/reset-pin")
    assert (response.status_code, response.json()["error"]) == (404, "appointment_not_found")


async def test_public_doctors_have_only_names_and_timings(
    browser: AsyncClient, sessions: Sessions, doctor: Doctor
) -> None:
    async with sessions.begin() as session:
        session.add(Doctor(name="Dr. Away", speciality="Testing", active=False))

    [shown] = (await browser.get("/public/doctors")).json()

    assert set(shown) == {"name", "speciality", "schedule"}
    assert shown["name"] == "Dr. Test"
    assert len(shown["schedule"]) == 14
