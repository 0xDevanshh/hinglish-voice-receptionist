"""Booking actions, shared by the dashboard API and the voice agent.

Each function runs in its own transaction, so pass a session that is not already in one.
Use a new session for each action: a failed action expires objects loaded before it.
Nothing here retries a failed write: if the connection drops while saving, we cannot know
whether the booking was saved, and trying again could book twice.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import ColumnElement, and_, select
from sqlalchemy.dialects.postgresql import insert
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
    PatientAlreadyExists,
    SameTime,
    SlotUnavailable,
)
from app.booking.validation import normalize_name, normalize_phone
from app.models import (
    BOOKED_SLOT_INDEX,
    Appointment,
    AppointmentAction,
    AppointmentEvent,
    AppointmentSource,
    AppointmentStatus,
    Department,
    Doctor,
    DoctorSchedule,
    Patient,
)

CLINIC_TIMEZONE = ZoneInfo("Asia/Kolkata")
SLOT_LENGTH = timedelta(minutes=30)


@dataclass(frozen=True)
class Actor:
    """Who is making a change, for the appointment's history."""

    kind: AppointmentSource
    staff_user_id: int | None = None


@dataclass(frozen=True)
class StaffAccess:
    """Passed in place of a patient ID by logged-in staff, who may change any booking of their
    own department. Take it from the login, never from the request."""

    department_id: int


@dataclass(frozen=True)
class NewPatient:
    """Someone's first booking. They are saved together with it, or not at all."""

    pin_hash: str = field(repr=False)


UNKNOWN_ACTOR = Actor(AppointmentSource.UNKNOWN)


@dataclass(frozen=True)
class DoctorDay:
    doctor: Doctor
    free_slots: list[datetime]


async def list_departments(session: AsyncSession) -> list[Department]:
    """Return every department with its hospital, one hospital after the other."""
    async with session.begin():
        departments = await session.scalars(
            select(Department).order_by(Department.hospital_id, Department.id)
        )
        return list(departments)


async def list_doctors(session: AsyncSession, department_id: int | None = None) -> list[Doctor]:
    """Return the doctors who are taking appointments, in one department or in all of them."""
    query = select(Doctor).where(Doctor.active).order_by(Doctor.name, Doctor.id)
    if department_id is not None:
        query = query.where(Doctor.department_id == department_id)
    async with session.begin():
        return list(await session.scalars(query))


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
    session: AsyncSession,
    doctor_id: int,
    on_date: date,
    *,
    department_id: int | None = None,
    now: datetime | None = None,
) -> list[datetime]:
    """Return free start times on a clinic (Asia/Kolkata) date, earliest first.

    With a department_id, a doctor of another department looks as if they did not exist.
    """
    now = now or datetime.now(UTC)
    async with session.begin():
        _, periods = await _get_doctor_and_periods(session, doctor_id, on_date, department_id)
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


async def get_free_slots_for_all(
    session: AsyncSession, on_date: date, *, department_id: int, now: datetime | None = None
) -> list[DoctorDay]:
    """Return a department's active doctors with their free start times on a clinic date."""
    now = now or datetime.now(UTC)
    doctors = await list_doctors(session, department_id)
    hours = await get_weekly_hours(session)
    start, end = day_bounds(on_date)
    async with session.begin():
        rows = await session.execute(
            select(Appointment.doctor_id, Appointment.start_time).where(
                Appointment.status == AppointmentStatus.BOOKED,
                Appointment.start_time >= start,
                Appointment.start_time < end,
                in_department(department_id),
            )
        )
        booked = {(doctor_id, start_time) for doctor_id, start_time in rows}
    return [
        DoctorDay(
            doctor,
            [
                slot
                for slot in _slots_in(
                    (p for p in hours.get(doctor.id, []) if p.weekday == on_date.weekday()), on_date
                )
                if slot > now and (doctor.id, slot) not in booked
            ],
        )
        for doctor in doctors
    ]


def day_bounds(day: date) -> tuple[datetime, datetime]:
    """Midnight to midnight in the clinic's time zone."""
    start = datetime.combine(day, datetime.min.time(), CLINIC_TIMEZONE)
    return start, start + timedelta(days=1)


def in_department(department_id: int) -> ColumnElement[bool]:
    """Only appointments with a doctor of this department."""
    if not isinstance(department_id, int):
        raise TypeError("A department ID is needed")
    return Appointment.doctor_id.in_(select(Doctor.id).where(Doctor.department_id == department_id))


async def check_slot(
    session: AsyncSession,
    doctor_id: int,
    start_time: datetime,
    *,
    department_id: int | None = None,
    now: datetime | None = None,
) -> tuple[Doctor, datetime]:
    """Check that a slot looks bookable, without booking it. Return it in clinic time.

    Someone else can still take the slot before it is booked.
    """
    now = now or datetime.now(UTC)
    async with session.begin():
        local_date = _check_clock_time(start_time, now).date()
        doctor, periods = await _get_doctor_and_periods(
            session, doctor_id, local_date, department_id
        )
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
    department_id: int | None = None,
    appointment_id: uuid.UUID | None = None,
    by: Actor = UNKNOWN_ACTOR,
    patient: int | NewPatient | None = None,
    now: datetime | None = None,
) -> Appointment:
    """Book a slot. Pass your own new appointment_id to be able to check the result later.

    `patient` owns the booking: the ID of someone whose PIN was checked, or a NewPatient, who is
    created with this phone number. Without one, only staff can see the booking.

    With a department_id, the doctor must belong to that department.
    """
    now = now or datetime.now(UTC)
    name = normalize_name(patient_name)
    phone = normalize_phone(patient_phone)
    try:
        async with session.begin():
            doctor = await _get_active_doctor(session, doctor_id, department_id)
            start_time = await _validate_start_time(session, doctor_id, start_time, now)
            if isinstance(patient, NewPatient):
                patient = await _create_patient(session, phone, patient)
            appointment = Appointment(
                id=appointment_id or uuid.uuid4(),
                doctor=doctor,
                patient_name=name,
                patient_phone=phone,
                start_time=start_time,
                status=AppointmentStatus.BOOKED,
                source=by.kind,
                patient_id=patient,
            )
            session.add(appointment)
            _record(session, appointment, AppointmentAction.BOOKED, by, new=start_time)
    except IntegrityError as error:
        _raise_if_slot_taken(error)
        raise
    return appointment


async def _create_patient(session: AsyncSession, phone: str, patient: NewPatient) -> int:
    """If two calls do this for one number, the second waits for the first and then fails."""
    patient_id = await session.scalar(
        insert(Patient)
        .values(phone=phone, pin_hash=patient.pin_hash)
        .on_conflict_do_nothing(index_elements=[Patient.phone])
        .returning(Patient.id)
    )
    if patient_id is None:
        raise PatientAlreadyExists
    return patient_id


async def get_appointment(
    session: AsyncSession, appointment_id: uuid.UUID, patient_phone: str
) -> Appointment | None:
    """Look at one booking of the patient with this number, to see whether a save worked."""
    async with session.begin():
        return await session.scalar(
            select(Appointment)
            .join(Patient, Patient.id == Appointment.patient_id)
            .where(Appointment.id == appointment_id, Patient.phone == patient_phone)
        )


async def find_upcoming_appointments(
    session: AsyncSession, patient_id: int, *, now: datetime | None = None
) -> list[Appointment]:
    """The booked appointments of one patient, whose PIN must have been checked already."""
    now = now or datetime.now(UTC)
    async with session.begin():
        appointments = await session.scalars(
            select(Appointment)
            .where(
                _owned_by(patient_id),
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
    owner: int | StaffAccess,
    new_start_time: datetime,
    by: Actor = UNKNOWN_ACTOR,
    now: datetime | None = None,
) -> Appointment:
    """Move a booking to another time with the same doctor.

    `owner` is the ID of the patient whose PIN was checked, or the StaffAccess of logged-in staff.

    This changes one row in one transaction, so any failure keeps the old booking.
    """
    now = now or datetime.now(UTC)
    try:
        async with session.begin():
            appointment = await _get_active_appointment(session, appointment_id, owner, now)
            if not appointment.doctor.active:
                raise DoctorInactive
            old_start_time = appointment.start_time
            new_start_time = await _validate_start_time(
                session, appointment.doctor_id, new_start_time, now
            )
            if new_start_time == old_start_time:
                raise SameTime
            appointment.start_time = new_start_time
            _record(
                session,
                appointment,
                AppointmentAction.RESCHEDULED,
                by,
                old=old_start_time,
                new=new_start_time,
            )
    except IntegrityError as error:
        _raise_if_slot_taken(error)
        raise
    return appointment


async def cancel_appointment(
    session: AsyncSession,
    *,
    appointment_id: uuid.UUID,
    owner: int | StaffAccess,
    by: Actor = UNKNOWN_ACTOR,
    now: datetime | None = None,
) -> Appointment:
    """Cancel a booking. `owner` works as in reschedule_appointment."""
    now = now or datetime.now(UTC)
    async with session.begin():
        appointment = await _get_active_appointment(session, appointment_id, owner, now)
        appointment.status = AppointmentStatus.CANCELLED
        _record(session, appointment, AppointmentAction.CANCELLED, by, old=appointment.start_time)
    return appointment


def _record(
    session: AsyncSession,
    appointment: Appointment,
    action: AppointmentAction,
    by: Actor,
    *,
    old: datetime | None = None,
    new: datetime | None = None,
) -> None:
    """Add to the history, in the same transaction as the change."""
    session.add(
        AppointmentEvent(
            appointment=appointment,
            action=action,
            actor=by.kind,
            staff_user_id=by.staff_user_id,
            old_start_time=old,
            new_start_time=new,
        )
    )


async def _get_active_doctor(
    session: AsyncSession, doctor_id: int, department_id: int | None
) -> Doctor:
    doctor = await session.get(Doctor, doctor_id, populate_existing=True)
    if doctor is None or department_id not in (None, doctor.department_id):
        raise DoctorNotFound
    if not doctor.active:
        raise DoctorInactive
    return doctor


async def _get_active_appointment(
    session: AsyncSession, appointment_id: uuid.UUID, owner: int | StaffAccess, now: datetime
) -> Appointment:
    """Find and lock a booking. One that `owner` may not change looks as if it did not exist."""
    is_staff = isinstance(owner, StaffAccess)
    allowed = in_department(owner.department_id) if is_staff else _owned_by(owner)
    query = select(Appointment).where(Appointment.id == appointment_id, allowed)
    appointment = await session.scalar(
        query.with_for_update(of=Appointment).execution_options(populate_existing=True)
    )
    if appointment is None:
        raise AppointmentNotFound
    if appointment.status != AppointmentStatus.BOOKED or appointment.start_time <= now:
        raise AppointmentNotActive
    return appointment


def _owned_by(patient_id: int) -> ColumnElement[bool]:
    # None would become "IS NULL" in SQL, which matches every booking without a patient.
    if not isinstance(patient_id, int):
        raise TypeError("A patient ID is needed")
    return Appointment.patient_id == patient_id


async def _get_doctor_and_periods(
    session: AsyncSession, doctor_id: int, on_date: date, department_id: int | None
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
    if not found or department_id not in (None, found[0][0].department_id):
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
