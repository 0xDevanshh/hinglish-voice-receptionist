"""Helpers for the dashboard tests. Every user and password here is made up."""

from httpx2 import ASGITransport, AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.main import app
from app.models import Patient, StaffRole, StaffUser
from app.staff import accounts
from app.staff.access import CSRF_HEADER

ORIGIN = "http://localhost:3000"
PASSWORD = "only-for-tests-91"
HEADERS = {"Origin": ORIGIN, CSRF_HEADER: "1"}


def make_client(**options: object) -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", headers=HEADERS, **options
    )


async def add_user(
    sessions: async_sessionmaker[AsyncSession], role: StaffRole, email: str | None = None
) -> StaffUser:
    async with sessions() as session:
        email = email or f"{role}@clinic.test"
        return await accounts.create_user(session, email, PASSWORD, role)


async def log_in(client: AsyncClient, email: str, password: str = PASSWORD) -> Response:
    return await client.post("/auth/login", json={"email": email, "password": password})


async def add_patient(
    sessions: async_sessionmaker[AsyncSession], phone: str = "+919876543210"
) -> int:
    """A patient for tests that do not use the PIN."""
    async with sessions.begin() as session:
        patient = Patient(phone=phone, pin_hash="unused")
        session.add(patient)
        await session.flush()
        return patient.id
