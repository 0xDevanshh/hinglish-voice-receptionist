"""Booking actions, shared by the HTTP API and (later) the voice agent.

Each function runs in its own transaction, so pass a session that is not already in one.
Use a new session for each action: a failed action expires objects loaded before it.
Nothing here retries a failed write: if the connection drops while saving, we cannot know
whether the booking was saved, and trying again could book twice.
"""

import uuid
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.booking.errors import (
    AppointmentNotActive,
    AppointmentNotFound,
    DoctorInactive,
    DoctorNotFound,
    InvalidSlotTime,
    OutsideSchedule,
    PastTime,
    SlotUnavailable,
)
from app.booking.validation import normalize_name, normalize_phone
from app.models import (
    BOOKED_SLOT_INDEX,
    Appointment,
    AppointmentStatus,
    Doctor,
    DoctorSchedule,
)

CLINIC_TIMEZONE = ZoneInfo("Asia/Kolkata")
SLOT_LENGTH = timedelta(minutes=30)


async def list_doctors(session: AsyncSession) -> list[Doctor]:
    """Return the doctors who are taking appointments."""
    async with session.begin():
        doctors = await session.scalars(
            select(Doctor).where(Doctor.active).order_by(Doctor.name, Doctor.id)
        )
        return list(doctors)


async def get_weekly_hours(session: AsyncSession) -> dict[int, list[DoctorSchedule]]:
    """Return every doctor's working periods by doctor ID, in weekday and time order."""
    hours: dict[int, list[DoctorSchedule]] = {}
    async with session.begin():
        periods = await session.scalars(
            select(DoctorSchedule).order_by(DoctorSchedule.weekday, DoctorSchedule.start_time)
        )
        for period in periods:
            hours.setdefault(period.doctor_id, []).append(period)
    return hours


async def get_free_slots(
    session: AsyncSession, doctor_id: int, on_date: date, *, now: datetime | None = None
) -> list[datetime]:
    """Return free start times on a clinic (Asia/Kolkata) date, earliest first."""
    now = now or datetime.now(UTC)
    async with session.begin():
        _, periods = await _get_doctor_and_periods(session, doctor_id, on_date)
        if on_date < now.astimezone(CLINIC_TIMEZONE).date():
            return []

        slots = _slots_in(periods, on_date)
        booked = set(
            await session.scalars(
                select(Appointment.start_time).where(
                    Appointment.doctor_id == doctor_id,
                    Appointment.status == AppointmentStatus.BOOKED,
                    Appointment.start_time.in_(slots),
                )
            )
        )
        return [slot for slot in slots if slot > now and slot not in booked]


async def check_slot(
    session: AsyncSession, doctor_id: int, start_time: datetime, *, now: datetime | None = None
) -> tuple[Doctor, datetime]:
    """Check that a slot looks bookable, without booking it. Return it in clinic time.

    Someone else can still take the slot before it is booked.
    """
    now = now or datetime.now(UTC)
    async with session.begin():
        local_date = _check_clock_time(start_time, now).date()
        doctor, periods = await _get_doctor_and_periods(session, doctor_id, local_date)
        start_time = _check_start_time(start_time, now, _slots_in(periods, local_date))
        taken = await session.scalar(
            select(Appointment.id).where(
                Appointment.doctor_id == doctor_id,
                Appointment.status == AppointmentStatus.BOOKED,
                Appointment.start_time == start_time,
            )
        )
        if taken:
            raise SlotUnavailable
    return doctor, start_time


async def book_appointment(
    session: AsyncSession,
    *,
    doctor_id: int,
    patient_name: str,
    patient_phone: str,
    start_time: datetime,
    appointment_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> Appointment:
    """Book a slot. Pass your own new appointment_id to be able to check the result later."""
    now = now or datetime.now(UTC)
    name = normalize_name(patient_name)
    phone = normalize_phone(patient_phone)
    try:
        async with session.begin():
            doctor = await _get_active_doctor(session, doctor_id)
            start_time = await _validate_start_time(session, doctor_id, start_time, now)
            appointment = Appointment(
                id=appointment_id or uuid.uuid4(),
                doctor=doctor,
                patient_name=name,
                patient_phone=phone,
                start_time=start_time,
                status=AppointmentStatus.BOOKED,
            )
            session.add(appointment)
    except IntegrityError as error:
        _raise_if_slot_taken(error)
        raise
    return appointment


async def get_appointment(
    session: AsyncSession, appointment_id: uuid.UUID, patient_phone: str
) -> Appointment | None:
    phone = normalize_phone(patient_phone)
    async with session.begin():
        return await session.scalar(
            select(Appointment).where(
                Appointment.id == appointment_id, Appointment.patient_phone == phone
            )
        )


async def find_upcoming_appointments(
    session: AsyncSession, patient_phone: str, *, now: datetime | None = None
) -> list[Appointment]:
    now = now or datetime.now(UTC)
    phone = normalize_phone(patient_phone)
    async with session.begin():
        appointments = await session.scalars(
            select(Appointment)
            .where(
                Appointment.patient_phone == phone,
                Appointment.status == AppointmentStatus.BOOKED,
                Appointment.start_time > now,
            )
            .order_by(Appointment.start_time)
        )
        return list(appointments)


async def reschedule_appointment(
    session: AsyncSession,
    *,
    appointment_id: uuid.UUID,
    patient_phone: str,
    new_start_time: datetime,
    now: datetime | None = None,
) -> Appointment:
    """Move a booking to another time with the same doctor.

    This changes one row in one transaction, so any failure keeps the old booking.
    """
    now = now or datetime.now(UTC)
    phone = normalize_phone(patient_phone)
    try:
        async with session.begin():
            appointment = await _get_active_appointment(session, appointment_id, phone, now)
            if not appointment.doctor.active:
                raise DoctorInactive
            appointment.start_time = await _validate_start_time(
                session, appointment.doctor_id, new_start_time, now
            )
    except IntegrityError as error:
        _raise_if_slot_taken(error)
        raise
    return appointment


async def cancel_appointment(
    session: AsyncSession,
    *,
    appointment_id: uuid.UUID,
    patient_phone: str,
    now: datetime | None = None,
) -> Appointment:
    now = now or datetime.now(UTC)
    phone = normalize_phone(patient_phone)
    async with session.begin():
        appointment = await _get_active_appointment(session, appointment_id, phone, now)
        appointment.status = AppointmentStatus.CANCELLED
    return appointment


async def _get_active_doctor(session: AsyncSession, doctor_id: int) -> Doctor:
    doctor = await session.get(Doctor, doctor_id, populate_existing=True)
    if doctor is None:
        raise DoctorNotFound
    if not doctor.active:
        raise DoctorInactive
    return doctor


async def _get_active_appointment(
    session: AsyncSession, appointment_id: uuid.UUID, phone: str, now: datetime
) -> Appointment:
    """Find and lock a booking. The phone must match, so an ID alone is not enough."""
    appointment = await session.scalar(
        select(Appointment)
        .where(Appointment.id == appointment_id, Appointment.patient_phone == phone)
        .with_for_update(of=Appointment)
        .execution_options(populate_existing=True)
    )
    if appointment is None:
        raise AppointmentNotFound
    if appointment.status != AppointmentStatus.BOOKED or appointment.start_time <= now:
        raise AppointmentNotActive
    return appointment


async def _get_doctor_and_periods(
    session: AsyncSession, doctor_id: int, on_date: date
) -> tuple[Doctor, list[DoctorSchedule]]:
    """Get an active doctor and the day's working periods in one trip to the database."""
    rows = await session.execute(
        select(Doctor, DoctorSchedule)
        .outerjoin(
            DoctorSchedule,
            and_(
                DoctorSchedule.doctor_id == Doctor.id,
                DoctorSchedule.weekday == on_date.weekday(),
            ),
        )
        .where(Doctor.id == doctor_id)
        .execution_options(populate_existing=True)
    )
    found = rows.all()
    if not found:
        raise DoctorNotFound
    doctor = found[0][0]
    if not doctor.active:
        raise DoctorInactive
    return doctor, [period for _, period in found if period is not None]


def _slots_in(periods: Iterable[DoctorSchedule], on_date: date) -> list[datetime]:
    slots: set[datetime] = set()
    for period in periods:
        slot = datetime.combine(on_date, period.start_time, CLINIC_TIMEZONE)
        end = datetime.combine(on_date, period.end_time, CLINIC_TIMEZONE)
        while slot + SLOT_LENGTH <= end:
            slots.add(slot)
            slot += SLOT_LENGTH
    return sorted(slots)


async def _validate_start_time(
    session: AsyncSession, doctor_id: int, start_time: datetime, now: datetime
) -> datetime:
    """Check a requested time and return it in clinic time.

    This does not check whether the slot is taken. Only the database can do that safely.
    """
    local_time = _check_clock_time(start_time, now)
    periods = await session.scalars(
        select(DoctorSchedule).where(
            DoctorSchedule.doctor_id == doctor_id,
            DoctorSchedule.weekday == local_time.weekday(),
        )
    )
    return _check_start_time(start_time, now, _slots_in(periods, local_time.date()))


def _check_start_time(start_time: datetime, now: datetime, slots: list[datetime]) -> datetime:
    local_time = _check_clock_time(start_time, now)
    if local_time not in slots:
        raise OutsideSchedule
    return local_time


def _check_clock_time(start_time: datetime, now: datetime) -> datetime:
    """Check everything that does not need the database, and convert to clinic time."""
    if start_time.utcoffset() is None:
        raise InvalidSlotTime
    try:
        local_time = start_time.astimezone(CLINIC_TIMEZONE)
    except OverflowError:
        raise InvalidSlotTime from None
    if local_time.minute % 30 or local_time.second or local_time.microsecond:
        raise InvalidSlotTime
    if local_time <= now:
        raise PastTime
    return local_time


def _raise_if_slot_taken(error: IntegrityError) -> None:
    diagnostics = getattr(error.orig, "diag", None)
    if getattr(diagnostics, "constraint_name", None) == BOOKED_SLOT_INDEX:
        raise SlotUnavailable from None
