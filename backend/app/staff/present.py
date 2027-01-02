"""Turns database rows into what a user may see.

Viewers get masked names and phone numbers. That happens here, on the server, so the real ones
never reach their browser.
"""

import uuid
from datetime import UTC, date, datetime, time
from typing import Annotated

from pydantic import AfterValidator, BaseModel

from app.agent.language import plain_doctor_name
from app.booking.service import CLINIC_TIMEZONE
from app.models import (
    Appointment,
    AppointmentEvent,
    AppointmentSource,
    AppointmentStatus,
    Doctor,
    DoctorSchedule,
    StaffRole,
    StaffUser,
)
from app.staff.reports import DoctorOverview, Summary

ClinicDatetime = Annotated[
    datetime, AfterValidator(lambda value: value.astimezone(CLINIC_TIMEZONE))
]


class DoctorOut(BaseModel):
    id: int
    name: str
    speciality: str


class AppointmentOut(BaseModel):
    id: uuid.UUID
    doctor: DoctorOut
    patient_name: str
    patient_phone: str
    start_time: ClinicDatetime
    status: str
    source: str
    can_change: bool  # Booked, not in the past, and this user may change it


class AppointmentPageOut(BaseModel):
    items: list[AppointmentOut]
    total: int
    page: int
    page_size: int


class EventOut(BaseModel):
    id: int
    action: str
    actor: str
    staff_email: str | None
    patient_name: str
    doctor_name: str
    old_start_time: ClinicDatetime | None
    new_start_time: ClinicDatetime | None
    created_at: ClinicDatetime


class EventPageOut(BaseModel):
    items: list[EventOut]
    total: int
    page: int
    page_size: int


class DayCount(BaseModel):
    day: date
    count: int


class SourceCount(BaseModel):
    source: str
    count: int


class SummaryOut(BaseModel):
    today: date
    booked_today: int
    cancelled_today: int
    free_slots_today: int
    ai_bookings_today: int
    bookings_by_day: list[DayCount]
    bookings_by_source: list[SourceCount]
    upcoming: list[AppointmentOut]


class PeriodOut(BaseModel):
    weekday: int  # 0 = Monday
    start_time: time
    end_time: time


class DoctorOverviewOut(DoctorOut):
    schedule: list[PeriodOut]
    free_slots_today: list[ClinicDatetime]


def show_name(name: str, user: StaffUser) -> str:
    """The full name for staff. For viewers, only the first letter of each word."""
    if user.role == StaffRole.STAFF:
        return name
    return " ".join(f"{word[0]}•••" for word in name.split())


def show_phone(phone: str, user: StaffUser) -> str:
    """The full number for staff. For viewers, only the last two digits."""
    return phone if user.role == StaffRole.STAFF else f"••••• •••{phone[-2:]}"


def show_doctor(doctor: Doctor) -> DoctorOut:
    return DoctorOut(
        id=doctor.id, name=plain_doctor_name(doctor.name), speciality=doctor.speciality
    )


def show_appointment(
    appointment: Appointment, user: StaffUser, now: datetime | None = None
) -> AppointmentOut:
    return AppointmentOut(
        id=appointment.id,
        doctor=show_doctor(appointment.doctor),
        patient_name=show_name(appointment.patient_name, user),
        patient_phone=show_phone(appointment.patient_phone, user),
        start_time=appointment.start_time,
        status=appointment.status,
        source=appointment.source,
        can_change=user.role == StaffRole.STAFF
        and appointment.status == AppointmentStatus.BOOKED
        and appointment.start_time > (now or datetime.now(UTC)),
    )


def show_event(event: AppointmentEvent, user: StaffUser) -> EventOut:
    by_staff = event.actor == AppointmentSource.STAFF and event.staff_user is not None
    return EventOut(
        id=event.id,
        action=event.action,
        actor=event.actor,
        # A viewer sees only "staff", not which person it was.
        staff_email=event.staff_user.email if by_staff and user.role == StaffRole.STAFF else None,
        patient_name=show_name(event.appointment.patient_name, user),
        doctor_name=plain_doctor_name(event.appointment.doctor.name),
        old_start_time=event.old_start_time,
        new_start_time=event.new_start_time,
        created_at=event.created_at,
    )


def show_summary(summary: Summary, user: StaffUser) -> SummaryOut:
    return SummaryOut(
        today=summary.today,
        booked_today=summary.booked_today,
        cancelled_today=summary.cancelled_today,
        free_slots_today=summary.free_slots_today,
        ai_bookings_today=summary.ai_bookings_today,
        bookings_by_day=[DayCount(day=day, count=count) for day, count in summary.bookings_by_day],
        bookings_by_source=[
            SourceCount(source=source, count=count)
            for source, count in summary.bookings_by_source.items()
        ],
        upcoming=[show_appointment(appointment, user) for appointment in summary.upcoming],
    )


def show_period(period: DoctorSchedule) -> PeriodOut:
    return PeriodOut(weekday=period.weekday, start_time=period.start_time, end_time=period.end_time)


def show_doctor_overview(overview: DoctorOverview) -> DoctorOverviewOut:
    return DoctorOverviewOut(
        **show_doctor(overview.doctor).model_dump(),
        schedule=[show_period(period) for period in overview.schedule],
        free_slots_today=overview.free_slots_today,
    )
