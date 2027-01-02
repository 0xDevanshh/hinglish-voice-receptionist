"""Staff see and change only their own department, whatever their browser sends."""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime, timedelta

import pytest
from httpx2 import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.booking import service
from app.booking.errors import AppointmentNotFound, DoctorNotFound
from app.booking.service import StaffAccess
from app.models import Appointment, Doctor, StaffRole
from tests.dashboard import add_doctor, add_user, choice_of, log_in, make_client
from tests.test_booking_api import book_by_voice, booking, tomorrow_at
from tests.test_patients import CONFIRM, VoiceCall, mine, patient_log_in

pytestmark = [pytest.mark.anyio, pytest.mark.db]

Sessions = async_sessionmaker[AsyncSession]
PHONE = "9876543210"
HEART = "Cardiology"


@dataclass
class Side:
    """One department, with a doctor and a booking for tomorrow."""

    doctor: Doctor
    booked: Appointment
    hour: int


@pytest.fixture
async def sides(api_database: None, sessions: Sessions) -> list[Side]:
    """Cardiology at City and at Lotus, and General Medicine at City. One patient visits all."""
    found = []
    for hospital, department, hour in [
        ("City Hospital", HEART, 10),
        ("Lotus Hospital", HEART, 11),
        ("City Hospital", "General Medicine", 14),
    ]:
        doctor = await add_doctor(sessions, f"Dr. Room {hour}", hospital, department)
        found.append(Side(doctor, await book_by_voice(sessions, doctor, tomorrow_at(hour)), hour))
    return found


async def open_dashboard(sessions: Sessions, role: StaffRole) -> AsyncIterator[AsyncClient]:
    """As a user of Cardiology at City Hospital."""
    user = await add_user(sessions, role, hospital="City Hospital", department=HEART)
    async with make_client() as client:
        response = await log_in(client, user.email, hospital="City Hospital", department=HEART)
        assert response.status_code == 200
        yield client


@pytest.fixture
async def staff(sides: list[Side], sessions: Sessions) -> AsyncIterator[AsyncClient]:
    async for client in open_dashboard(sessions, StaffRole.STAFF):
        yield client


@pytest.mark.parametrize("role", list(StaffRole))
async def test_every_page_shows_one_department(
    role: StaffRole, sides: list[Side], sessions: Sessions
) -> None:
    async for client in open_dashboard(sessions, role):
        await check_every_page(client, sides)


async def check_every_page(client: AsyncClient, sides: list[Side]) -> None:
    own, lotus, general = sides
    day = tomorrow_at(10)[:10]
    # Asking for another department changes nothing.
    tricks = {"department_id": lotus.doctor.department_id, "hospital_id": 2}

    async def get(path: str, **params: object) -> dict | list:
        response = await client.get(path, params=params | tricks)
        assert response.status_code == 200
        for other in (lotus, general):
            assert other.doctor.name not in response.text
            assert str(other.booked.id) not in response.text
        return response.json()

    page = await get("/appointments", day=day)
    assert [item["id"] for item in page["items"]] == [str(own.booked.id)]
    assert page["total"] == 1
    assert (await get("/appointments", day=day, doctor_id=lotus.doctor.id))["total"] == 0
    assert [d["id"] for d in await get("/doctors")] == [own.doctor.id]
    assert [d["id"] for d in await get("/dashboard/doctors")] == [own.doctor.id]
    activity = await get("/dashboard/activity")
    assert (activity["total"], activity["items"][0]["doctor_name"]) == (1, "Dr. Room 10")

    summary = await get("/dashboard/summary")
    assert sum(item["count"] for item in summary["bookings_by_day"]) == 1
    assert {s["source"]: s["count"] for s in summary["bookings_by_source"]}["voice"] == 1
    assert summary["ai_bookings_today"] == 1
    assert [a["id"] for a in summary["upcoming"]] == [str(own.booked.id)]
    assert summary["free_slots_today"] <= 6  # One doctor, not three


async def test_numbers_for_today_count_one_department(
    staff: AsyncClient, sides: list[Side], sessions: Sessions
) -> None:
    today = datetime.fromisoformat(tomorrow_at(0)) - timedelta(days=1)
    async with sessions.begin() as session:
        for number, side in enumerate(sides):
            moved = today.replace(hour=side.hour)
            status = "booked" if number == 0 else "cancelled"
            await session.execute(
                update(Appointment)
                .where(Appointment.id == side.booked.id)
                .values(start_time=moved, status=status)
            )

    summary = (await staff.get("/dashboard/summary")).json()

    assert (summary["booked_today"], summary["cancelled_today"]) == (1, 0)


async def test_another_department_looks_empty(
    staff: AsyncClient, sides: list[Side], sessions: Sessions
) -> None:
    """Every ID here is real, and each answer is the same as for an ID that does not exist."""
    search = (await staff.post("/appointments/search", json={"patient_phone": PHONE})).json()
    assert [item["id"] for item in search["items"]] == [str(sides[0].booked.id)]

    async with sessions.begin() as session:  # An inactive doctor must not look different
        await session.execute(
            update(Doctor).where(Doctor.id == sides[2].doctor.id).values(active=False)
        )
    day = tomorrow_at(10)[:10]
    missing_doctor, missing_booking = 999_999, uuid.uuid4()
    for side in sides[1:]:
        theirs, own_department = side.doctor, sides[0].doctor.department_id
        body = booking(theirs, start_time=tomorrow_at(15)) | {"department_id": own_department}
        for real, missing in [
            (
                await staff.get(f"/doctors/{theirs.id}/slots?date={day}"),
                await staff.get(f"/doctors/{missing_doctor}/slots?date={day}"),
            ),
            (
                await staff.post("/appointments", json=body),
                await staff.post("/appointments", json=body | {"doctor_id": missing_doctor}),
            ),
            (
                await staff.post(f"/appointments/{side.booked.id}/cancel"),
                await staff.post(f"/appointments/{missing_booking}/cancel"),
            ),
            (
                await staff.post(
                    f"/appointments/{side.booked.id}/reschedule",
                    json={"new_start_time": tomorrow_at(14)},
                ),
                await staff.post(
                    f"/appointments/{missing_booking}/reschedule",
                    json={"new_start_time": tomorrow_at(14)},
                ),
            ),
        ]:
            assert (real.status_code, real.text) == (404, missing.text)
            assert missing.status_code == 404
    async with sessions() as session:
        rows = (await session.scalars(select(Appointment).order_by(Appointment.start_time))).all()
    assert [(row.id, row.status) for row in rows] == [(s.booked.id, "booked") for s in sides]


async def test_the_booking_service_checks_the_department_too(
    sides: list[Side], sessions: Sessions
) -> None:
    city, lotus, _ = sides
    async with sessions() as session:
        with pytest.raises(AppointmentNotFound):
            await service.cancel_appointment(
                session,
                appointment_id=lotus.booked.id,
                owner=StaffAccess(city.doctor.department_id),
            )
    async with sessions() as session:
        with pytest.raises(DoctorNotFound):
            await service.book_appointment(
                session,
                doctor_id=lotus.doctor.id,
                department_id=city.doctor.department_id,
                patient_name="Asha",
                patient_phone=PHONE,
                start_time=datetime.fromisoformat(tomorrow_at(14)),
            )
    with pytest.raises(TypeError):
        service.in_department(None)


async def test_one_patient_sees_bookings_from_two_hospitals(
    sides: list[Side], sessions: Sessions
) -> None:
    phone_call = VoiceCall(sessions, sides[0].doctor)
    await phone_call.book(hour=11)
    phone_call.doctor = sides[1].doctor
    phone_call.conversation.choice = choice_of(sides[1].doctor)
    await phone_call.ask_to_book(hour=14)
    await phone_call.say("Haan", CONFIRM)

    async with make_client() as browser:
        await patient_log_in(browser)
        upcoming = (await mine(browser))["upcoming"]

    assert [(item["hospital"], item["department"]) for item in upcoming] == [
        ("City Hospital", HEART),
        ("Lotus Hospital", HEART),
    ]
