"""Add fictional doctors to the development database: uv run python -m app.seed

Safe to run twice: a doctor who already exists is left unchanged.
"""

import asyncio
from datetime import time

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import close_engine, get_engine
from app.models import Doctor, DoctorSchedule
from app.redaction import install as hide_secrets

MON, TUE, WED, THU, FRI, SAT = range(6)

# (name, speciality, working days, periods on each of those days)
DOCTORS = [
    (
        "Dr. Asha Verma (Demo)",
        "General Physician",
        [MON, TUE, WED, THU, FRI, SAT],
        [(time(9), time(13)), (time(14), time(17))],
    ),
    (
        "Dr. Rohan Mehta (Demo)",
        "Dentist",
        [MON, WED, FRI],
        [(time(10), time(13)), (time(16), time(19))],
    ),
    (
        "Dr. Neha Iyer (Demo)",
        "Dermatologist",
        [TUE, THU, SAT],
        [(time(11), time(14, 30))],
    ),
]


async def seed_doctors(session: AsyncSession) -> int:
    """Add any missing demo doctors and return how many were added."""
    added = 0
    async with session.begin():
        for name, speciality, weekdays, periods in DOCTORS:
            if await session.scalar(select(Doctor.id).where(Doctor.name == name).limit(1)):
                continue
            doctor = Doctor(name=name, speciality=speciality, active=True)
            session.add(doctor)
            await session.flush()
            session.add_all(
                DoctorSchedule(doctor_id=doctor.id, weekday=weekday, start_time=start, end_time=end)
                for weekday in weekdays
                for start, end in periods
            )
            added += 1
    return added


async def main() -> None:
    try:
        async with AsyncSession(get_engine()) as session:
            added = await seed_doctors(session)
        print(f"Added {added} demo doctors ({len(DOCTORS) - added} already there).")
    finally:
        await close_engine()


if __name__ == "__main__":
    hide_secrets(output=True)
    asyncio.run(main())
