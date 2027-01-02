"""Helpers for the dashboard tests. Every user and password here is made up."""

from datetime import time

from httpx2 import ASGITransport, AsyncClient, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.conversation import Choice, Place
from app.agent.language import plain_doctor_name
from app.main import app
from app.models import (
    Department,
    Doctor,
    DoctorSchedule,
    Hospital,
    Patient,
    StaffRole,
    StaffUser,
)
from app.staff import accounts
from app.staff.access import CSRF_HEADER

ORIGIN = "http://localhost:3000"
PASSWORD = "only-for-tests-91"
HEADERS = {"Origin": ORIGIN, CSRF_HEADER: "1"}
HOSPITAL, DEPARTMENT = "City Hospital", "General Medicine"  # Used unless a test names others


def make_client(**options: object) -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers=HEADERS, **options
    )


async def add_department(
    sessions: async_sessionmaker[AsyncSession],
    hospital: str = HOSPITAL,
    department: str = DEPARTMENT,
) -> Department:
    """Return this department, and create it and its hospital if they are new."""
    async with sessions.begin() as session:
        place = await session.scalar(select(Hospital).where(Hospital.name == hospital))
        place = place or Hospital(name=hospital)
        session.add(place)
        await session.flush()
        found = await session.scalar(
            select(Department).where(
                Department.hospital_id == place.id, Department.name == department
            )
        )
        found = found or Department(name=department, hospital=place)
        session.add(found)
        return found


async def add_doctor(
    sessions: async_sessionmaker[AsyncSession],
    name: str,
    hospital: str = HOSPITAL,
    department: str = DEPARTMENT,
) -> Doctor:
    """Works every day, 10:00-12:00 and 14:00-15:00."""
    place = await add_department(sessions, hospital, department)
    async with sessions.begin() as session:
        doctor = Doctor(name=name, speciality="Testing", active=True, department_id=place.id)
        session.add(doctor)
        await session.flush()
        await session.refresh(doctor, ["department"])
        session.add_all(
            DoctorSchedule(doctor_id=doctor.id, weekday=weekday, start_time=start, end_time=end)
            for weekday in range(7)
            for start, end in [(time(10), time(12)), (time(14), time(15))]
        )
    return doctor


def choice_of(doctor: Doctor) -> Choice:
    """As if the patient had already chosen this doctor in the conversation."""
    department = doctor.department
    return Choice(
        Place(department.hospital_id, department.hospital.name),
        Place(department.id, department.name),
        Place(doctor.id, plain_doctor_name(doctor.name)),
    )


async def add_user(
    sessions: async_sessionmaker[AsyncSession],
    role: StaffRole,
    email: str | None = None,
    *,
    hospital: str = HOSPITAL,
    department: str = DEPARTMENT,
) -> StaffUser:
    place = await add_department(sessions, hospital, department)
    async with sessions() as session:
        return await accounts.create_user(
            session,
            email or f"{role}@clinic.test",
            PASSWORD,
            role,
            name="Test Person",
            department_id=place.id,
        )


async def log_in(
    client: AsyncClient,
    email: str,
    password: str = PASSWORD,
    *,
    hospital: str = HOSPITAL,
    department: str = DEPARTMENT,
) -> Response:
    """Log in like the form does, which gets the hospitals first."""
    hospitals = (await client.get("/public/hospitals")).json()
    place = next(h for h in hospitals if h["name"] == hospital)
    chosen = next(d for d in place["departments"] if d["name"] == department)
    return await client.post(
        "/auth/login",
        json={
            "hospital_id": place["id"],
            "department_id": chosen["id"],
            "email": email,
            "password": password,
        },
    )


async def add_patient(
    sessions: async_sessionmaker[AsyncSession], phone: str = "+919876543210"
) -> int:
    """A patient for tests that do not use the PIN."""
    async with sessions.begin() as session:
        patient = Patient(phone=phone, pin_hash="unused")
        session.add(patient)
        await session.flush()
        return patient.id
