"""The booking service without a database: closed on Sundays, and full on Friday 11 January."""

import uuid
from contextlib import asynccontextmanager
from datetime import date, datetime, time
from types import SimpleNamespace
from typing import Any

import pytest

from app.agent.conversation import Patient
from app.booking import service
from app.booking.errors import OutsideSchedule, SlotUnavailable
from app.booking.service import CLINIC_TIMEZONE
from app.models import Department, Doctor, Hospital
from app.seed import HOSPITALS

CITY = Hospital(id=1, name="City Hospital")
GENERAL = Department(id=1, hospital_id=1, hospital=CITY, name="General Medicine")
VERMA = Doctor(
    id=1,
    name="Dr. Asha Verma (Demo)",
    speciality="General",
    active=True,
    department_id=1,
    department=GENERAL,
)
PATIENT = Patient(phone="+919876543210", id=1)  # The PIN was right
FULL_DAY = date(2030, 1, 11)


def no_database() -> Any:
    @asynccontextmanager
    async def session():
        yield None

    return session()


def patch_clinic(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    doctor = VERMA
    appointment = SimpleNamespace(
        id=uuid.uuid4(),
        doctor_id=1,
        doctor=doctor,
        patient_name="Asha Rao",
        patient_phone=PATIENT.phone,
        start_time=datetime(2030, 1, 8, 10, tzinfo=CLINIC_TIMEZONE),
    )
    state = SimpleNamespace(booked=[], moved=[])

    async def list_departments(_: Any) -> list[Department]:
        return [GENERAL]

    async def list_doctors(_: Any) -> list[Doctor]:
        return [doctor]

    async def get_weekly_hours(_: Any) -> dict[int, list[Any]]:
        periods = [
            SimpleNamespace(weekday=day, start_time=time(9), end_time=time(12)) for day in range(6)
        ]
        return {1: periods}

    async def get_free_slots(_: Any, __: int, day: date, **___: Any) -> list[datetime]:
        if day.weekday() == 6 or day == FULL_DAY:
            return []
        return [datetime.combine(day, time(hour), CLINIC_TIMEZONE) for hour in (9, 10, 11)]

    async def check_slot(_: Any, __: int, start: datetime, **___: Any) -> Any:
        if start.weekday() == 6:
            raise OutsideSchedule
        if start.date() == FULL_DAY:
            raise SlotUnavailable
        return doctor, start

    async def book(_: Any, **details: Any) -> Any:
        state.booked.append(details["start_time"])
        return SimpleNamespace(patient_id=1)

    async def find(*_: Any, **__: Any) -> list[Any]:
        return [appointment]

    async def move(_: Any, **details: Any) -> Any:
        state.moved.append(details["new_start_time"])
        return SimpleNamespace(patient_id=1)

    for name, fake in {
        "list_departments": list_departments,
        "list_doctors": list_doctors,
        "get_weekly_hours": get_weekly_hours,
        "get_free_slots": get_free_slots,
        "check_slot": check_slot,
        "book_appointment": book,
        "find_upcoming_appointments": find,
        "reschedule_appointment": move,
    }.items():
        monkeypatch.setattr(service, name, fake)
    return state


def patch_hospitals(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """All the demo hospitals from the seed, with 10:00 free on every day."""
    departments, doctors, hours = [], [], {}
    for name, places in HOSPITALS.items():
        hospital = Hospital(id=len(departments) + 1, name=name)
        for department_name, people in places.items():
            department = Department(
                id=len(departments) + 1,
                hospital_id=hospital.id,
                hospital=hospital,
                name=department_name,
            )
            departments.append(department)
            for doctor_name, weekdays, periods in people:
                doctor = Doctor(
                    id=len(doctors) + 1,
                    name=doctor_name,
                    speciality=department_name,
                    active=True,
                    department_id=department.id,
                    department=department,
                )
                doctors.append(doctor)
                hours[doctor.id] = [
                    SimpleNamespace(weekday=day, start_time=start, end_time=end)
                    for day in weekdays
                    for start, end in periods
                ]
    state = SimpleNamespace(booked=[])

    def find(doctor_id: int, department_id: int) -> Doctor:
        doctor = doctors[doctor_id - 1]
        assert doctor.department_id == department_id
        return doctor

    async def list_departments(_: Any) -> list[Department]:
        return departments

    async def list_doctors(_: Any) -> list[Doctor]:
        return doctors

    async def get_weekly_hours(_: Any) -> dict[int, list[Any]]:
        return hours

    async def get_free_slots(
        _: Any, doctor_id: int, day: date, *, department_id: int, now: datetime
    ) -> list[datetime]:
        find(doctor_id, department_id)
        return [datetime.combine(day, time(10), CLINIC_TIMEZONE)]

    async def check_slot(
        _: Any, doctor_id: int, start: datetime, *, department_id: int, now: datetime
    ) -> Any:
        return find(doctor_id, department_id), start

    async def book(_: Any, **details: Any) -> Any:
        find(details["doctor_id"], details["department_id"])
        state.booked.append(details)
        return SimpleNamespace(patient_id=1)

    for name, fake in {
        "list_departments": list_departments,
        "list_doctors": list_doctors,
        "get_weekly_hours": get_weekly_hours,
        "get_free_slots": get_free_slots,
        "check_slot": check_slot,
        "book_appointment": book,
    }.items():
        monkeypatch.setattr(service, name, fake)
    return state
