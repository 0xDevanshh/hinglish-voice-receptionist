import logging
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timedelta

import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.booking.service import CLINIC_TIMEZONE
from app.database import DatabaseNotConfigured, get_session
from app.main import app
from app.models import Doctor

pytestmark = pytest.mark.anyio

NAME = "Test Patient"
PHONE = "9876543210"


def tomorrow_at(hour: int) -> str:
    tomorrow = datetime.now(CLINIC_TIMEZONE) + timedelta(days=1)
    return tomorrow.replace(hour=hour, minute=0, second=0, microsecond=0).isoformat()


@pytest.fixture
async def client() -> AsyncIterator[AsyncClient]:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
    app.dependency_overrides.clear()


@pytest.fixture
async def db_client(client: AsyncClient, sessions: async_sessionmaker[AsyncSession]) -> AsyncClient:
    async def get_test_session() -> AsyncIterator[AsyncSession]:
        async with sessions() as session:
            yield session

    app.dependency_overrides[get_session] = get_test_session
    return client


@pytest.mark.db
async def test_booking_flow(
    db_client: AsyncClient, doctor: Doctor, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    start, new_start = tomorrow_at(10), tomorrow_at(14)
    patient = {"patient_phone": PHONE}

    [listed] = (await db_client.get("/doctors")).json()
    assert listed == {"id": doctor.id, "name": "Dr. Test", "speciality": "Testing"}

    slots_url = f"/doctors/{doctor.id}/slots?date={start[:10]}"
    assert start in (await db_client.get(slots_url)).json()["slots"]

    body = {**patient, "doctor_id": doctor.id, "patient_name": NAME, "start_time": start}
    booked = await db_client.post("/appointments", json=body)
    assert booked.status_code == 201
    assert booked.json()["start_time"] == start
    assert start.endswith("+05:30")

    taken = await db_client.post("/appointments", json=body)
    assert taken.status_code == 409
    assert taken.json()["error"] == "slot_unavailable"

    url = f"/appointments/{booked.json()['id']}"
    moved = await db_client.post(f"{url}/reschedule", json={**patient, "new_start_time": new_start})
    assert moved.status_code == 200
    [upcoming] = (await db_client.post("/appointments/lookup", json=patient)).json()
    assert upcoming["start_time"] == new_start

    cancelled = await db_client.post(f"{url}/cancel", json=patient)
    assert cancelled.json()["status"] == "cancelled"
    assert (await db_client.post(f"{url}/cancel", json=patient)).status_code == 409
    assert (await db_client.post("/appointments/lookup", json=patient)).json() == []

    assert NAME not in caplog.text
    assert PHONE not in caplog.text


@pytest.mark.db
async def test_error_status_codes(db_client: AsyncClient, doctor: Doctor) -> None:
    body = {
        "doctor_id": doctor.id,
        "patient_name": NAME,
        "patient_phone": PHONE,
        "start_time": tomorrow_at(10),
    }

    async def post(**changes: object) -> tuple[int, str | None]:
        response = await db_client.post("/appointments", json=body | changes)
        return response.status_code, response.json().get("error")

    assert await post(doctor_id=999) == (404, "doctor_not_found")
    assert await post(patient_phone="12345") == (422, "invalid_phone_number")
    assert await post(start_time=tomorrow_at(12)) == (422, "outside_schedule")
    assert await post(start_time="2020-01-01T10:00:00+05:30") == (422, "past_time")
    assert await post(start_time="2030-01-01T10:00:00") == (422, None)

    unknown = await db_client.post(
        f"/appointments/{uuid.uuid4()}/cancel", json={"patient_phone": PHONE}
    )
    assert unknown.status_code == 404


@pytest.mark.parametrize(
    "error",
    [
        OperationalError("SELECT hidden-value", {}, Exception("hidden-value")),
        DatabaseNotConfigured("hidden-value"),
    ],
)
async def test_database_failure_hides_details(
    client: AsyncClient, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    def broken_session() -> None:
        raise error

    app.dependency_overrides[get_session] = broken_session

    response = await client.get("/doctors")

    assert response.status_code == 503
    assert response.json()["error"] == "database_unavailable"
    assert "hidden-value" not in response.text
    assert "hidden-value" not in caplog.text


async def test_no_endpoint_lists_patients_or_puts_a_phone_in_the_url() -> None:
    paths = app.openapi()["paths"]

    assert "get" not in paths["/appointments"]
    assert not [path for path in paths if "phone" in path]
