"""Reads for the dashboard. All days are clinic days (Asia/Kolkata).

Each one is limited to a single department, which comes from the login.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import Date, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import contains_eager, joinedload

from app.booking import service
from app.booking.service import CLINIC_TIMEZONE, day_bounds
from app.booking.validation import normalize_phone
from app.models import (
    Appointment,
    AppointmentEvent,
    AppointmentSource,
    AppointmentStatus,
    Doctor,
    DoctorSchedule,
)

PAGE_SIZE = 20
CHART_DAYS = 7
UPCOMING = 6
AI_SOURCES = {AppointmentSource.VOICE, AppointmentSource.CHAT}


@dataclass(frozen=True)
class Summary:
    today: date
    booked_today: int
    cancelled_today: int
    free_slots_today: int
    ai_bookings_today: int  # Made today, for any date
    bookings_by_day: list[tuple[date, int]]  # By the day they were made, oldest first
    bookings_by_source: dict[str, int]  # Made in the same days
    upcoming: list[Appointment]


@dataclass(frozen=True)
class Page[T]:
    items: list[T]
    total: int


@dataclass(frozen=True)
class DoctorOverview:
    doctor: Doctor
    schedule: list[DoctorSchedule]
    free_slots_today: list[datetime]


async def get_summary(
    session: AsyncSession, department_id: int, *, now: datetime | None = None
) -> Summary:
    now = now or datetime.now(UTC)
    today = now.astimezone(CLINIC_TIMEZONE).date()
    start, end = day_bounds(today)
    first_day = today - timedelta(days=CHART_DAYS - 1)
    mine = service.in_department(department_id)
    days = await service.get_free_slots_for_all(
        session, today, department_id=department_id, now=now
    )

    async with session.begin():
        statuses = await session.execute(
            select(Appointment.status, func.count())
            .where(mine, Appointment.start_time >= start, Appointment.start_time < end)
            .group_by(Appointment.status)
        )
        by_status = {status: count for status, count in statuses}
        made_on = cast(func.timezone(CLINIC_TIMEZONE.key, Appointment.created_at), Date)
        made = (
            await session.execute(
                select(made_on, Appointment.source, func.count())
                .where(
                    mine,
                    Appointment.created_at >= day_bounds(first_day)[0],
                    Appointment.created_at < end,
                )
                .group_by(made_on, Appointment.source)
            )
        ).all()
        upcoming = list(
            await session.scalars(
                select(Appointment)
                .where(
                    mine,
                    Appointment.status == AppointmentStatus.BOOKED,
                    Appointment.start_time > now,
                )
                .order_by(Appointment.start_time, Appointment.id)
                .limit(UPCOMING)
            )
        )

    by_day = {first_day + timedelta(days=offset): 0 for offset in range(CHART_DAYS)}
    by_source = {source.value: 0 for source in AppointmentSource}
    for day, source, count in made:
        by_day[day] += count
        by_source[source] += count
    return Summary(
        today=today,
        booked_today=by_status.get(AppointmentStatus.BOOKED, 0),
        cancelled_today=by_status.get(AppointmentStatus.CANCELLED, 0),
        free_slots_today=sum(len(day.free_slots) for day in days),
        ai_bookings_today=sum(
            count for day, source, count in made if day == today and source in AI_SOURCES
        ),
        bookings_by_day=list(by_day.items()),
        bookings_by_source=by_source,
        upcoming=upcoming,
    )


async def list_appointments(
    session: AsyncSession,
    department_id: int,
    *,
    day: date | None = None,
    doctor_id: int | None = None,
    status: AppointmentStatus | None = None,
    phone: str | None = None,
    page: int = 1,
) -> Page[Appointment]:
    """One page of appointments: one day in time order, or one phone number, newest first."""
    conditions = [service.in_department(department_id)]
    if day is not None:
        start, end = day_bounds(day)
        conditions += [Appointment.start_time >= start, Appointment.start_time < end]
    if doctor_id is not None:
        conditions.append(Appointment.doctor_id == doctor_id)
    if status is not None:
        conditions.append(Appointment.status == status)
    if phone is not None:
        conditions.append(Appointment.patient_phone == normalize_phone(phone))
    order = Appointment.start_time if phone is None else Appointment.start_time.desc()

    async with session.begin():
        total = await session.scalar(
            select(func.count()).select_from(Appointment).where(*conditions)
        )
        items = await session.scalars(
            select(Appointment)
            .where(*conditions)
            .order_by(order, Appointment.doctor_id, Appointment.created_at, Appointment.id)
            .offset((page - 1) * PAGE_SIZE)
            .limit(PAGE_SIZE)
        )
        return Page(list(items), total or 0)


async def list_events(
    session: AsyncSession, department_id: int, *, page: int = 1
) -> Page[AppointmentEvent]:
    """One page of the history of changes, newest first."""
    async with session.begin():
        mine = service.in_department(department_id)
        total = await session.scalar(
            select(func.count())
            .select_from(AppointmentEvent)
            .join(AppointmentEvent.appointment)
            .where(mine)
        )
        events = await session.scalars(
            select(AppointmentEvent)
            .join(AppointmentEvent.appointment)
            .where(mine)
            .options(
                contains_eager(AppointmentEvent.appointment).joinedload(Appointment.doctor),
                joinedload(AppointmentEvent.staff_user),
            )
            .order_by(AppointmentEvent.created_at.desc(), AppointmentEvent.id.desc())
            .offset((page - 1) * PAGE_SIZE)
            .limit(PAGE_SIZE)
        )
        return Page(list(events), total or 0)


async def get_doctors(
    session: AsyncSession, department_id: int, *, now: datetime | None = None
) -> list[DoctorOverview]:
    now = now or datetime.now(UTC)
    days = await service.get_free_slots_for_all(
        session, now.astimezone(CLINIC_TIMEZONE).date(), department_id=department_id, now=now
    )
    hours = await service.get_weekly_hours(session)
    return [
        DoctorOverview(day.doctor, hours.get(day.doctor.id, []), day.free_slots) for day in days
    ]
