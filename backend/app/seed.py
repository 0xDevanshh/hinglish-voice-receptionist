"""Add fictional hospitals, departments and doctors: uv run python -m app.seed

Safe to run twice: anything that already exists is left unchanged.
"""

import asyncio
from datetime import time

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import close_engine, get_engine
from app.models import Department, Doctor, DoctorSchedule, Hospital
from app.redaction import install as hide_secrets

MON, TUE, WED, THU, FRI, SAT = range(6)

FULL_DAY = [(time(9), time(13)), (time(14), time(17))]
MORNING = [(time(9), time(13))]
LATE_MORNING = [(time(10), time(13, 30))]
AFTERNOON = [(time(14), time(18))]
SPLIT_DAY = [(time(10), time(13)), (time(16), time(19))]

SPECIALITIES = {
    "General Medicine": "General Physician",
    "Cardiology": "Cardiologist",
    "Orthopaedics": "Orthopaedic Surgeon",
    "Paediatrics": "Paediatrician",
}

# Two doctors for each department: (name, working days, periods on each of those days).
# Short hospital names that sound different from each other are easier to say in a call.
HOSPITALS = {
    "City Hospital": {
        "General Medicine": [
            ("Dr. Asha Verma (Demo)", [MON, TUE, WED, THU, FRI, SAT], FULL_DAY),
            ("Dr. Vikram Rao (Demo)", [MON, WED, FRI], SPLIT_DAY),
        ],
        "Cardiology": [
            ("Dr. Arjun Menon (Demo)", [MON, TUE, THU, FRI], LATE_MORNING),
            ("Dr. Rekha Shah (Demo)", [TUE, WED, SAT], AFTERNOON),
        ],
        "Orthopaedics": [
            ("Dr. Sameer Khan (Demo)", [MON, WED, THU, SAT], MORNING),
            ("Dr. Nisha Desai (Demo)", [TUE, THU, FRI], SPLIT_DAY),
        ],
        "Paediatrics": [
            ("Dr. Meera Nair (Demo)", [MON, TUE, WED, THU, FRI], MORNING),
            ("Dr. Tarun Bose (Demo)", [WED, FRI, SAT], AFTERNOON),
        ],
    },
    "Lotus Hospital": {
        "General Medicine": [
            ("Dr. Anil Kulkarni (Demo)", [MON, TUE, WED, THU, FRI], FULL_DAY),
            ("Dr. Farah Ali (Demo)", [TUE, THU, SAT], LATE_MORNING),
        ],
        "Cardiology": [
            ("Dr. Deepak Reddy (Demo)", [MON, WED, FRI], SPLIT_DAY),
            ("Dr. Leela Thomas (Demo)", [TUE, THU, SAT], MORNING),
        ],
        "Orthopaedics": [
            ("Dr. Manish Gupta (Demo)", [TUE, WED, FRI, SAT], LATE_MORNING),
            ("Dr. Ritu Saxena (Demo)", [MON, THU], FULL_DAY),
        ],
        "Paediatrics": [
            ("Dr. Nandini Das (Demo)", [MON, TUE, THU, SAT], MORNING),
            ("Dr. Imran Sheikh (Demo)", [MON, WED, FRI], AFTERNOON),
        ],
    },
    "Sunrise Hospital": {
        "General Medicine": [
            ("Dr. Harish Patel (Demo)", [MON, TUE, WED, FRI, SAT], FULL_DAY),
            ("Dr. Jaya Pillai (Demo)", [MON, THU, SAT], AFTERNOON),
        ],
        "Cardiology": [
            ("Dr. Kiran Bhat (Demo)", [TUE, WED, FRI], MORNING),
            ("Dr. Omar Siddiqui (Demo)", [MON, THU, SAT], LATE_MORNING),
        ],
        "Orthopaedics": [
            ("Dr. Prakash Yadav (Demo)", [MON, TUE, THU, FRI], FULL_DAY),
            ("Dr. Shalini Roy (Demo)", [WED, SAT], LATE_MORNING),
        ],
        "Paediatrics": [
            ("Dr. Usha Malhotra (Demo)", [MON, WED, THU, FRI], SPLIT_DAY),
            ("Dr. Gautam Sen (Demo)", [TUE, SAT], MORNING),
        ],
    },
}
DOCTOR_COUNT = sum(len(doctors) for h in HOSPITALS.values() for doctors in h.values())


async def seed_doctors(session: AsyncSession) -> int:
    """Add what is missing and return how many doctors were added."""
    added = 0
    async with session.begin():
        for hospital_name, departments in HOSPITALS.items():
            hospital = await session.scalar(select(Hospital).where(Hospital.name == hospital_name))
            if hospital is None:
                hospital = Hospital(name=hospital_name)
                session.add(hospital)
                await session.flush()
            for department_name, doctors in departments.items():
                department = await session.scalar(
                    select(Department).where(
                        Department.hospital_id == hospital.id, Department.name == department_name
                    )
                )
                if department is None:
                    department = Department(hospital=hospital, name=department_name)
                    session.add(department)
                    await session.flush()
                for doctor in doctors:
                    added += await _add_doctor(session, department, *doctor)
    return added


async def _add_doctor(
    session: AsyncSession,
    department: Department,
    name: str,
    weekdays: list[int],
    periods: list[tuple[time, time]],
) -> bool:
    if await session.scalar(select(Doctor.id).where(Doctor.name == name).limit(1)):
        return False
    doctor = Doctor(
        name=name, speciality=SPECIALITIES[department.name], department=department, active=True
    )
    session.add(doctor)
    await session.flush()
    session.add_all(
        DoctorSchedule(doctor_id=doctor.id, weekday=weekday, start_time=start, end_time=end)
        for weekday in weekdays
        for start, end in periods
    )
    return True


async def main() -> None:
    try:
        async with AsyncSession(get_engine()) as session:
            added = await seed_doctors(session)
        print(f"Added {added} demo doctors ({DOCTOR_COUNT - added} already there).")
    finally:
        await close_engine()


if __name__ == "__main__":
    hide_secrets(output=True)
    asyncio.run(main())
