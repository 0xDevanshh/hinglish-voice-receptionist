"""The dashboard's endpoints, as staff and as a viewer."""

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timedelta

import pytest
from httpx2 import AsyncClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.booking import service
from app.booking.errors import SlotUnavailable
from app.booking.service import CLINIC_TIMEZONE, Actor
from app.database import DatabaseNotConfigured, get_read_session
from app.main import app
from app.models import Appointment, AppointmentSource, Doctor, StaffRole
from app.staff import reports
from tests.dashboard import add_user, log_in, make_client

pytestmark = pytest.mark.anyio

NAME = "Test Patient"
PHONE = "9876543210"
VOICE = Actor(AppointmentSource.VOICE)
Sessions = async_sessionmaker[AsyncSession]


def tomorrow_at(hour: int) -> str:
    tomorrow = datetime.now(CLINIC_TIMEZONE) + timedelta(days=1)
    return tomorrow.replace(hour=hour, minute=0, second=0, microsecond=0).isoformat()


async def logged_in(sessions: Sessions, role: StaffRole) -> AsyncIterator[AsyncClient]:
    user = await add_user(sessions, role)
    async with make_client() as client:
        assert (await log_in(client, user.email)).status_code == 200
        yield client


@pytest.fixture
async def staff(api_database: None, sessions: Sessions) -> AsyncIterator[AsyncClient]:
    async for client in logged_in(sessions, StaffRole.STAFF):
        yield client


@pytest.fixture
async def viewer(api_database: None, sessions: Sessions) -> AsyncIterator[AsyncClient]:
    async for client in logged_in(sessions, StaffRole.VIEWER):
        yield client


def booking(doctor: Doctor, **changes: object) -> dict[str, object]:
    body = {
        "doctor_id": doctor.id,
        "patient_name": NAME,
        "patient_phone": PHONE,
        "start_time": tomorrow_at(10),
    }
    return body | changes


async def book_by_voice(sessions: Sessions, doctor: Doctor, start: str) -> Appointment:
    async with sessions() as session:
        return await service.book_appointment(
            session,
            doctor_id=doctor.id,
            patient_name=NAME,
            patient_phone=PHONE,
            start_time=datetime.fromisoformat(start),
            by=VOICE,
        )


@pytest.mark.db
async def test_staff_manage_appointments(
    staff: AsyncClient, doctor: Doctor, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    start, new_start = tomorrow_at(10), tomorrow_at(14)
    day = {"day": start[:10]}

    [listed] = (await staff.get("/doctors")).json()
    assert listed == {"id": doctor.id, "name": "Dr. Test", "speciality": "Testing"}
    slots_url = f"/doctors/{doctor.id}/slots?date={start[:10]}"
    assert start in (await staff.get(slots_url)).json()["slots"]

    booked = await staff.post("/appointments", json=booking(doctor))
    assert booked.status_code == 201
    assert booked.json()["start_time"] == start
    assert start.endswith("+05:30")
    taken = await staff.post("/appointments", json=booking(doctor))
    assert (taken.status_code, taken.json()["error"]) == (409, "slot_unavailable")

    page = (await staff.get("/appointments", params=day)).json()
    assert page["total"] == 1
    [item] = page["items"]
    assert (item["patient_name"], item["patient_phone"]) == (NAME, f"+91{PHONE}")
    assert (item["source"], item["can_change"]) == ("staff", True)

    url = f"/appointments/{item['id']}"
    moved = await staff.post(f"{url}/reschedule", json={"new_start_time": new_start})
    assert moved.status_code == 200
    same = await staff.post(f"{url}/reschedule", json={"new_start_time": new_start})
    assert (same.status_code, same.json()["error"]) == (422, "same_time")
    found = (await staff.post("/appointments/search", json={"patient_phone": PHONE})).json()
    assert [row["start_time"] for row in found["items"]] == [new_start]

    assert (await staff.post(f"{url}/cancel")).json()["status"] == "cancelled"
    assert (await staff.post(f"{url}/cancel")).status_code == 409

    history = (await staff.get("/dashboard/activity")).json()
    assert [
        (e["action"], e["actor"], e["staff_email"], e["old_start_time"], e["new_start_time"])
        for e in history["items"]
    ] == [
        ("cancelled", "staff", "staff@clinic.test", new_start, None),
        ("rescheduled", "staff", "staff@clinic.test", start, new_start),
        ("booked", "staff", "staff@clinic.test", None, start),
    ]
    assert NAME not in caplog.text
    assert PHONE not in caplog.text


@pytest.mark.db
async def test_filters_and_pages(
    staff: AsyncClient, doctor: Doctor, sessions: Sessions, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reports, "PAGE_SIZE", 2)
    for hour in (10, 11, 14):
        await book_by_voice(sessions, doctor, tomorrow_at(hour))
    day = tomorrow_at(10)[:10]

    async def hours(**params: object) -> tuple[int, list[str]]:
        body = (await staff.get("/appointments", params={"day": day} | params)).json()
        return body["total"], [item["start_time"][11:13] for item in body["items"]]

    assert await hours() == (3, ["10", "11"])
    assert await hours(page=2) == (3, ["14"])
    assert await hours(status="cancelled") == (0, [])
    assert await hours(doctor_id=doctor.id + 1) == (0, [])
    assert await hours(day="2020-01-01") == (0, [])


@pytest.mark.db
async def test_viewer_gets_masked_details_and_changes_nothing(
    viewer: AsyncClient, doctor: Doctor, sessions: Sessions
) -> None:
    start = tomorrow_at(10)
    booked = await book_by_voice(sessions, doctor, start)
    url = f"/appointments/{booked.id}"

    pages = {
        path: await viewer.get(path)
        for path in (
            f"/appointments?day={start[:10]}",
            "/dashboard/summary",
            "/dashboard/activity",
            "/dashboard/doctors",
            "/doctors",
            f"/doctors/{doctor.id}/slots?date={start[:10]}",
        )
    }
    for response in pages.values():
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
    [item] = pages[f"/appointments?day={start[:10]}"].json()["items"]
    assert (item["patient_name"], item["patient_phone"]) == ("T••• P•••", "••••• •••10")
    assert item["can_change"] is False
    [event] = pages["/dashboard/activity"].json()["items"]
    assert (event["actor"], event["patient_name"]) == ("voice", "T••• P•••")
    for response in pages.values():  # Not in the raw answers either
        assert NAME not in response.text and PHONE not in response.text

    for path, body in [
        ("/appointments", booking(doctor, start_time=tomorrow_at(11))),
        ("/appointments/search", {"patient_phone": PHONE}),
        (f"{url}/reschedule", {"new_start_time": tomorrow_at(14)}),
        (f"{url}/cancel", None),
    ]:
        response = await viewer.post(path, json=body)
        assert (response.status_code, response.json()["error"]) == (403, "not_allowed")
    async with sessions() as session:
        [unchanged] = (await reports.list_appointments(session, doctor.department_id)).items
        assert (unchanged.status, unchanged.start_time.isoformat()) == (
            "booked",
            booked.start_time.astimezone(unchanged.start_time.tzinfo).isoformat(),
        )


@pytest.mark.db
async def test_viewer_does_not_see_which_staff_member(
    viewer: AsyncClient, doctor: Doctor, sessions: Sessions
) -> None:
    user = await add_user(sessions, StaffRole.STAFF, "secret.name@clinic.test")
    async with make_client() as staff:
        await log_in(staff, user.email)
        assert (await staff.post("/appointments", json=booking(doctor))).status_code == 201

    response = await viewer.get("/dashboard/activity")

    assert response.json()["items"][0]["actor"] == "staff"
    assert "secret.name" not in response.text


@pytest.mark.db
async def test_staff_and_voice_want_the_same_slot(
    staff: AsyncClient, doctor: Doctor, sessions: Sessions
) -> None:
    by_staff, by_voice = await asyncio.gather(
        staff.post("/appointments", json=booking(doctor)),
        book_by_voice(sessions, doctor, tomorrow_at(10)),
        return_exceptions=True,
    )

    voice_won = not isinstance(by_voice, Exception)
    assert voice_won or isinstance(by_voice, SlotUnavailable)
    assert by_staff.status_code == (409 if voice_won else 201)
    async with sessions() as session:
        [booked] = (await reports.list_appointments(session, doctor.department_id)).items
        history = await reports.list_events(session, doctor.department_id)
    assert booked.source == ("voice" if voice_won else "staff")
    assert history.total == 1  # The loser leaves nothing in the history


@pytest.mark.db
async def test_summary_uses_clinic_days(doctor: Doctor, sessions: Sessions) -> None:
    """10 January in Asia/Kolkata is from 18:30 UTC on the 9th to 18:30 UTC on the 10th."""
    async with sessions.begin() as session:

        def add(start: str, made: str, source: str, status: str = "booked") -> None:
            session.add(
                Appointment(
                    doctor_id=doctor.id,
                    patient_name=NAME,
                    patient_phone=f"+91{PHONE}",
                    start_time=datetime.fromisoformat(f"{start}+05:30"),
                    created_at=datetime.fromisoformat(f"{made}+05:30"),
                    source=source,
                    status=status,
                )
            )

        add("2030-01-09 23:30", "2030-01-03 23:59", "unknown")  # One minute before the chart
        add("2030-01-10 00:00", "2030-01-04 00:00", "chat")  # The chart's first minute
        add("2030-01-10 10:00", "2030-01-09 23:59", "voice")
        add("2030-01-10 11:00", "2030-01-10 00:00", "voice", "cancelled")
        add("2030-01-10 23:30", "2030-01-10 00:30", "staff")
        add("2030-01-11 00:00", "2030-01-10 00:40", "chat")

    async with sessions() as session:
        now = datetime.fromisoformat("2030-01-10 00:45+05:30")  # Still 9 January in UTC
        summary = await reports.get_summary(session, doctor.department_id, now=now)

    assert str(summary.today) == "2030-01-10"
    assert (summary.booked_today, summary.cancelled_today) == (3, 1)
    assert summary.free_slots_today == 5  # Six slots, and 10:00 is taken
    assert summary.ai_bookings_today == 2
    assert [(day.day, count) for day, count in summary.bookings_by_day] == [
        (4, 1), (5, 0), (6, 0), (7, 0), (8, 0), (9, 1), (10, 3),
    ]  # fmt: skip
    assert summary.bookings_by_source == {"voice": 2, "chat": 2, "staff": 1, "unknown": 0}
    starts = [a.start_time.astimezone(CLINIC_TIMEZONE).strftime("%d %H") for a in summary.upcoming]
    assert starts == ["10 10", "10 23", "11 00"]


@pytest.mark.db
async def test_doctor_overview(staff: AsyncClient, doctor: Doctor) -> None:
    [overview] = (await staff.get("/dashboard/doctors")).json()

    assert len(overview["schedule"]) == 14
    assert overview["schedule"][0] == {
        "weekday": 0,
        "start_time": "10:00:00",
        "end_time": "12:00:00",
    }


@pytest.mark.db
async def test_error_status_codes(staff: AsyncClient, doctor: Doctor) -> None:
    async def post(**changes: object) -> tuple[int, str | None]:
        response = await staff.post("/appointments", json=booking(doctor, **changes))
        return response.status_code, response.json().get("error")

    assert await post(doctor_id=999) == (404, "doctor_not_found")
    assert await post(patient_phone="12345") == (422, "invalid_phone_number")
    assert await post(start_time=tomorrow_at(12)) == (422, "outside_schedule")
    assert await post(start_time="2020-01-01T10:00:00+05:30") == (422, "past_time")
    assert await post(start_time="2030-01-01T10:00:00") == (422, "invalid_request")
    unknown = await staff.post(f"/appointments/{uuid.uuid4()}/cancel")
    assert unknown.status_code == 404


@pytest.mark.parametrize(
    "error",
    [
        OperationalError("SELECT hidden-value", {}, Exception("hidden-value")),
        DatabaseNotConfigured("hidden-value"),
    ],
)
async def test_database_failure_hides_details(
    caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    def broken_session() -> None:
        raise error

    app.dependency_overrides[get_read_session] = broken_session
    async with make_client() as client:
        response = await client.get("/doctors")
    app.dependency_overrides.clear()

    assert response.status_code == 503
    assert response.json()["error"] == "database_unavailable"
    assert "hidden-value" not in response.text
    assert "hidden-value" not in caplog.text


async def test_no_phone_number_in_any_url() -> None:
    for path, item in app.openapi()["paths"].items():
        assert "phone" not in path
        names = [p["name"] for method in item.values() for p in method.get("parameters", [])]
        assert not [name for name in names if "phone" in name]
