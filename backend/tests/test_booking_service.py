import asyncio
import uuid
from datetime import UTC, date, datetime, time, timedelta

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.booking import service
from app.booking.errors import (
    AppointmentNotActive,
    AppointmentNotFound,
    BookingError,
    DoctorInactive,
    DoctorNotFound,
    InvalidPatientName,
    InvalidPhoneNumber,
    InvalidSlotTime,
    OutsideSchedule,
    PastTime,
    SlotUnavailable,
)
from app.booking.service import CLINIC_TIMEZONE, StaffAccess
from app.models import Appointment, AppointmentStatus, Doctor, DoctorSchedule
from app.seed import DOCTOR_COUNT, HOSPITALS, seed_doctors
from tests.dashboard import add_patient

pytestmark = [pytest.mark.db, pytest.mark.anyio]

PHONE = "+919876543210"
OTHER_PHONE = "+919876543211"
TODAY = date(2030, 1, 7)  # A Monday
NOW = datetime(2030, 1, 7, 8, 0, tzinfo=CLINIC_TIMEZONE)


def at(hour: int, minute: int = 0, *, day: int = 7) -> datetime:
    return datetime(2030, 1, day, hour, minute, tzinfo=CLINIC_TIMEZONE)


async def book(
    session: AsyncSession,
    doctor: Doctor,
    start_time: datetime,
    *,
    phone: str = PHONE,
    name: str = "Test Patient",
    account: int | None = None,
    now: datetime = NOW,
) -> Appointment:
    return await service.book_appointment(
        session,
        doctor_id=doctor.id,
        patient_name=name,
        patient_phone=phone,
        start_time=start_time,
        patient=account,
        now=now,
    )


@pytest.fixture
async def account(sessions: async_sessionmaker[AsyncSession]) -> int:
    return await add_patient(sessions, PHONE)


@pytest.fixture
async def other_account(sessions: async_sessionmaker[AsyncSession]) -> int:
    return await add_patient(sessions, OTHER_PHONE)


async def set_inactive(session: AsyncSession, doctor: Doctor) -> None:
    async with session.begin():
        await session.execute(update(Doctor).where(Doctor.id == doctor.id).values(active=False))


async def count_booked(session: AsyncSession) -> int:
    async with session.begin():
        return await session.scalar(
            select(func.count())
            .select_from(Appointment)
            .where(Appointment.status == AppointmentStatus.BOOKED)
        )


# Doctors and free slots


async def test_only_active_doctors_are_listed(session: AsyncSession, doctor: Doctor) -> None:
    assert [d.id for d in await service.list_doctors(session)] == [doctor.id]

    await set_inactive(session, doctor)

    assert await service.list_doctors(session) == []


async def test_free_slots_skip_lunch_and_booked_slots(
    session: AsyncSession, doctor: Doctor
) -> None:
    await book(session, doctor, at(10, 30))

    slots = await service.get_free_slots(session, doctor.id, TODAY, now=NOW)

    assert slots == [at(10), at(11), at(11, 30), at(14), at(14, 30)]


async def test_free_slots_skip_times_that_have_passed(
    session: AsyncSession, doctor: Doctor
) -> None:
    assert await service.get_free_slots(session, doctor.id, TODAY, now=at(14)) == [at(14, 30)]
    assert await service.get_free_slots(session, doctor.id, date(2030, 1, 6), now=NOW) == []


async def test_free_slots_need_an_active_doctor(session: AsyncSession, doctor: Doctor) -> None:
    with pytest.raises(DoctorNotFound):
        await service.get_free_slots(session, 999, TODAY, now=NOW)

    await set_inactive(session, doctor)

    with pytest.raises(DoctorInactive):
        await service.get_free_slots(session, doctor.id, TODAY, now=NOW)


# Booking


async def test_booking_is_saved(session: AsyncSession, doctor: Doctor, account: int) -> None:
    appointment = await book(session, doctor, at(10), phone="98765 43210", account=account)

    assert appointment.status == AppointmentStatus.BOOKED
    assert appointment.patient_phone == PHONE
    assert appointment.created_at is not None
    found = await service.find_upcoming_appointments(session, account, now=NOW)
    assert [a.id for a in found] == [appointment.id]
    assert found[0].start_time == at(10)


async def test_booking_accepts_the_same_time_in_utc(session: AsyncSession, doctor: Doctor) -> None:
    appointment = await book(session, doctor, datetime(2030, 1, 7, 4, 30, tzinfo=UTC))

    assert appointment.start_time == at(10)


INVALID_TIMES = {
    "yesterday": (at(10, day=6), PastTime),
    "right now": (NOW, PastTime),
    "before opening": (at(9, 30), OutsideSchedule),
    "lunch": (at(12), OutsideSchedule),
    "closing time": (at(15), OutsideSchedule),
    "not on a half hour": (at(10, 15), InvalidSlotTime),
    "has seconds": (at(10) + timedelta(seconds=1), InvalidSlotTime),
    "no time zone": (datetime(2030, 1, 7, 10, 0), InvalidSlotTime),
    "too far ahead": (datetime.max.replace(tzinfo=UTC), InvalidSlotTime),
}


async def test_invalid_times_are_rejected(
    session: AsyncSession, doctor: Doctor, account: int
) -> None:
    original_id = (await book(session, doctor, at(11), account=account)).id

    for case, (start_time, expected_error) in INVALID_TIMES.items():
        with pytest.raises(BookingError) as booking:
            await book(session, doctor, start_time)
        with pytest.raises(BookingError) as rescheduling:
            await service.reschedule_appointment(
                session,
                appointment_id=original_id,
                owner=StaffAccess(doctor.department_id),
                new_start_time=start_time,
                now=NOW,
            )
        assert (booking.type, rescheduling.type) == (expected_error, expected_error), case

    [kept] = await service.find_upcoming_appointments(session, account, now=NOW)
    assert (kept.id, kept.start_time) == (original_id, at(11))


async def test_invalid_patient_and_doctor_are_rejected(
    session: AsyncSession, doctor: Doctor
) -> None:
    with pytest.raises(InvalidPhoneNumber):
        await book(session, doctor, at(10), phone="12345")
    with pytest.raises(InvalidPatientName):
        await book(session, doctor, at(10), name=" ")
    with pytest.raises(DoctorNotFound):
        await book(session, Doctor(id=999), at(10))

    await set_inactive(session, doctor)

    with pytest.raises(DoctorInactive):
        await book(session, doctor, at(10))
    assert await count_booked(session) == 0


async def test_taken_slot_is_rejected(session: AsyncSession, doctor: Doctor) -> None:
    await book(session, doctor, at(10))

    with pytest.raises(SlotUnavailable):
        await book(session, doctor, at(10), phone=OTHER_PHONE)

    assert await count_booked(session) == 1


# Cancelling


async def test_cancelled_slot_can_be_booked_again(
    session: AsyncSession, doctor: Doctor, account: int
) -> None:
    first = await book(session, doctor, at(10), account=account)

    cancelled = await service.cancel_appointment(
        session, appointment_id=first.id, owner=StaffAccess(doctor.department_id), now=NOW
    )

    assert cancelled.status == AppointmentStatus.CANCELLED
    assert cancelled.updated_at > cancelled.created_at
    assert await service.find_upcoming_appointments(session, account, now=NOW) == []
    assert at(10) in await service.get_free_slots(session, doctor.id, TODAY, now=NOW)
    second = await book(session, doctor, at(10), phone=OTHER_PHONE)
    assert second.id != first.id


async def test_changes_need_the_right_account_and_an_active_booking(
    session: AsyncSession, doctor: Doctor, account: int, other_account: int
) -> None:
    owned_id = (await book(session, doctor, at(10), account=account)).id
    unowned_id = (await book(session, doctor, at(11))).id

    async def cancel(appointment_id: uuid.UUID, owner: int, now: datetime = NOW) -> None:
        await service.cancel_appointment(
            session, appointment_id=appointment_id, owner=owner, now=now
        )

    async def reschedule(appointment_id: uuid.UUID, owner: int, now: datetime = NOW) -> None:
        await service.reschedule_appointment(
            session, appointment_id=appointment_id, owner=owner, new_start_time=at(14), now=now
        )

    assert await service.find_upcoming_appointments(session, other_account, now=NOW) == []
    assert await service.get_appointment(session, owned_id, OTHER_PHONE) is None
    assert (await service.get_appointment(session, owned_id, PHONE)).id == owned_id
    with pytest.raises(TypeError):  # Not "every booking without an account"
        await service.find_upcoming_appointments(session, None, now=NOW)
    for change in (cancel, reschedule):
        for wrong_id, owner in [(owned_id, other_account), (unowned_id, account)]:
            with pytest.raises(AppointmentNotFound):
                await change(wrong_id, owner)
        with pytest.raises(TypeError):
            await change(unowned_id, None)
        with pytest.raises(AppointmentNotActive):
            await change(owned_id, account, at(10))

    await cancel(owned_id, account)

    for change in (cancel, reschedule):
        with pytest.raises(AppointmentNotActive):
            await change(owned_id, account)


# Rescheduling


async def test_reschedule_moves_the_booking(session: AsyncSession, doctor: Doctor) -> None:
    appointment = await book(session, doctor, at(10))

    moved = await service.reschedule_appointment(
        session,
        appointment_id=appointment.id,
        owner=StaffAccess(doctor.department_id),
        new_start_time=at(14),
        now=NOW,
    )

    assert (moved.id, moved.start_time) == (appointment.id, at(14))
    slots = await service.get_free_slots(session, doctor.id, TODAY, now=NOW)
    assert at(10) in slots
    assert at(14) not in slots


async def test_failed_reschedule_keeps_the_original_booking(
    sessions: async_sessionmaker[AsyncSession],
    session: AsyncSession,
    doctor: Doctor,
    account: int,
) -> None:
    original_id = (await book(session, doctor, at(10), account=account)).id
    await book(session, doctor, at(11), phone=OTHER_PHONE)

    with pytest.raises(SlotUnavailable):
        await service.reschedule_appointment(
            session,
            appointment_id=original_id,
            owner=StaffAccess(doctor.department_id),
            new_start_time=at(11),
            now=NOW,
        )

    async with sessions() as fresh_session:
        [kept] = await service.find_upcoming_appointments(fresh_session, account, now=NOW)
    assert (kept.id, kept.start_time) == (original_id, at(10))


async def test_reschedule_needs_an_active_doctor(session: AsyncSession, doctor: Doctor) -> None:
    appointment = await book(session, doctor, at(10))
    await set_inactive(session, doctor)

    with pytest.raises(DoctorInactive):
        await service.reschedule_appointment(
            session,
            appointment_id=appointment.id,
            owner=StaffAccess(doctor.department_id),
            new_start_time=at(14),
            now=NOW,
        )


# Simultaneous requests


async def test_two_simultaneous_bookings_have_one_winner(
    sessions: async_sessionmaker[AsyncSession], doctor: Doctor
) -> None:
    async with sessions() as first, sessions() as second:
        results = await asyncio.gather(
            book(first, doctor, at(10)),
            book(second, doctor, at(10), phone=OTHER_PHONE),
            return_exceptions=True,
        )

    assert sorted(type(result).__name__ for result in results) == ["Appointment", "SlotUnavailable"]
    async with sessions() as session:
        assert await count_booked(session) == 1


async def test_second_booking_waits_for_the_first_to_commit(
    sessions: async_sessionmaker[AsyncSession], doctor: Doctor
) -> None:
    """Force the worst case: the first booking is written but not yet committed."""
    async with sessions() as first, sessions() as second:
        async with first.begin():
            first.add(
                Appointment(
                    doctor_id=doctor.id,
                    patient_name="Test Patient",
                    patient_phone=PHONE,
                    start_time=at(10),
                )
            )
            await first.flush()
            first_connection = await first.scalar(text("SELECT pg_backend_pid()"))

            # The second connection cannot see the first booking, so the slot looks free.
            assert at(10) in await service.get_free_slots(second, doctor.id, TODAY, now=NOW)
            async with second.begin():
                second_connection = await second.scalar(text("SELECT pg_backend_pid()"))
            assert first_connection != second_connection

            second_booking = asyncio.create_task(book(second, doctor, at(10), phone=OTHER_PHONE))
            done, _ = await asyncio.wait({second_booking}, timeout=2)
            assert not done

        with pytest.raises(SlotUnavailable):
            await second_booking


async def test_database_rejects_overlapping_times(session: AsyncSession, doctor: Doctor) -> None:
    with pytest.raises(IntegrityError, match="ck_appointments_half_hour"):
        async with session.begin():
            session.add(
                Appointment(
                    doctor_id=doctor.id,
                    patient_name="Test Patient",
                    patient_phone=PHONE,
                    start_time=at(10, 15),
                )
            )


# Asia/Kolkata dates around midnight


async def test_clinic_date_is_used_around_midnight(session: AsyncSession, doctor: Doctor) -> None:
    async with session.begin():
        session.add_all(
            [
                # Monday night, and early Tuesday (which is still Monday in UTC).
                DoctorSchedule(
                    doctor_id=doctor.id, weekday=0, start_time=time(23), end_time=time(23, 30)
                ),
                DoctorSchedule(
                    doctor_id=doctor.id, weekday=1, start_time=time(0), end_time=time(1)
                ),
            ]
        )
    tuesday = date(2030, 1, 8)

    early = await book(session, doctor, datetime(2030, 1, 7, 18, 30, tzinfo=UTC))

    assert early.start_time == at(0, day=8)
    monday_slots = await service.get_free_slots(session, doctor.id, TODAY, now=NOW)
    tuesday_slots = await service.get_free_slots(session, doctor.id, tuesday, now=NOW)
    assert monday_slots[-1] == at(23)
    assert tuesday_slots[0] == at(0, 30, day=8)

    # 18:45 UTC on Monday is 00:15 on Tuesday at the clinic.
    after_midnight = datetime(2030, 1, 7, 18, 45, tzinfo=UTC)
    assert await service.get_free_slots(session, doctor.id, TODAY, now=after_midnight) == []
    slots = await service.get_free_slots(session, doctor.id, tuesday, now=after_midnight)
    assert slots[0] == at(0, 30, day=8)


# Seed data


async def test_seed_is_safe_to_run_twice(session: AsyncSession) -> None:
    assert await seed_doctors(session) == DOCTOR_COUNT
    assert await seed_doctors(session) == 0
    assert len(await service.list_doctors(session)) == DOCTOR_COUNT
    departments = await service.list_departments(session)
    assert len(departments) == 12
    assert len({department.name for department in departments}) == 4
    assert list(dict.fromkeys(d.hospital.name for d in departments)) == list(HOSPITALS)
    for department in departments:
        assert len(await service.list_doctors(session, department.id)) == 2
