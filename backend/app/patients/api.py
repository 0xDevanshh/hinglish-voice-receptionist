"""HTTP endpoints for patients: login, their own appointments, and the public hospital list."""

import logging
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.language import plain_doctor_name
from app.booking import service
from app.booking.errors import InvalidPhoneNumber
from app.booking.validation import normalize_phone
from app.database import get_read_session, get_session
from app.models import Appointment, AppointmentStatus
from app.patients import bookings, pins
from app.patients.access import PATIENT_COOKIE, CurrentPatient, client_ip
from app.staff import accounts
from app.staff.access import check_same_site, delete_cookie, read_cookie, set_cookie
from app.staff.errors import PatientLoginFailed, StaffError
from app.staff.present import ClinicDatetime, PeriodOut, show_period

logger = logging.getLogger(__name__)
router = APIRouter(tags=["patients"])

Session = Annotated[AsyncSession, Depends(get_session)]
ReadSession = Annotated[AsyncSession, Depends(get_read_session)]
SameSite = Depends(check_same_site)


class LoginIn(BaseModel):
    """Anything extra is refused. Errors never repeat what was sent."""

    model_config = ConfigDict(extra="forbid")

    phone: str = Field(max_length=30)
    pin: str = Field(max_length=20)


class PatientOut(BaseModel):
    phone: str


class PublicDoctorOut(BaseModel):
    name: str
    speciality: str
    schedule: list[PeriodOut]


class PublicDepartmentOut(BaseModel):
    id: int
    name: str
    doctors: list[PublicDoctorOut]


class PublicHospitalOut(BaseModel):
    id: int
    name: str
    departments: list[PublicDepartmentOut]


class BookingOut(BaseModel):
    hospital: str
    department: str
    doctor_name: str
    speciality: str
    start_time: ClinicDatetime
    patient_name: str
    patient_phone: str
    status: str


class MyAppointmentsOut(BaseModel):
    upcoming: list[BookingOut]
    past: list[BookingOut]
    cancelled: list[BookingOut]


@router.get("/public/hospitals")
async def list_hospitals(session: ReadSession) -> list[PublicHospitalOut]:
    """Open to everyone, for the home page and the staff login form.

    It has no slots, doctor IDs or patient details. Knowing a department's ID gives no access.
    """
    doctors: dict[int, list[PublicDoctorOut]] = {}
    hours = await service.get_weekly_hours(session)
    for doctor in await service.list_doctors(session):
        doctors.setdefault(doctor.department_id, []).append(
            PublicDoctorOut(
                name=plain_doctor_name(doctor.name),
                speciality=doctor.speciality,
                schedule=[show_period(period) for period in hours.get(doctor.id, [])],
            )
        )
    hospitals: dict[int, PublicHospitalOut] = {}
    for department in await service.list_departments(session):
        hospital = hospitals.setdefault(
            department.hospital_id,
            PublicHospitalOut(
                id=department.hospital_id, name=department.hospital.name, departments=[]
            ),
        )
        hospital.departments.append(
            PublicDepartmentOut(
                id=department.id, name=department.name, doctors=doctors.get(department.id, [])
            )
        )
    return list(hospitals.values())


@router.post("/patient/auth/login", dependencies=[SameSite])
async def log_in(
    body: LoginIn, request: Request, response: Response, session: Session
) -> PatientOut:
    try:
        try:
            phone = normalize_phone(body.phone)
        except InvalidPhoneNumber:
            raise PatientLoginFailed from None
        if not pins.is_pin(body.pin):
            raise PatientLoginFailed
        patient, token = await pins.log_in(
            session,
            phone,
            body.pin,
            ip=client_ip(request),
            old_token=read_cookie(request, PATIENT_COOKIE),
        )
    except StaffError as error:
        logger.info("patient_login outcome=%s", error.code)
        raise
    logger.info("patient_login outcome=ok")
    set_cookie(response, PATIENT_COOKIE, token, accounts.SESSION_LIFETIME)
    return PatientOut(phone=patient.phone)


@router.post("/patient/auth/logout", status_code=204, dependencies=[SameSite])
async def log_out(request: Request, session: Session) -> Response:
    if token := read_cookie(request, PATIENT_COOKIE):
        await accounts.log_out(session, token, kind=accounts.PATIENTS)
    response = Response(status_code=204)
    delete_cookie(response, PATIENT_COOKIE)
    return response


@router.get("/patient/auth/me")
async def who_am_i(patient: CurrentPatient) -> PatientOut:
    return PatientOut(phone=patient.phone)


@router.get("/patient/appointments")
async def my_appointments(patient: CurrentPatient, session: ReadSession) -> MyAppointmentsOut:
    now = datetime.now(UTC)
    found = await bookings.list_for_patient(session, patient.id)
    booked = [a for a in found if a.status == AppointmentStatus.BOOKED]
    return MyAppointmentsOut(
        # The soonest first here, and the latest first in the other two.
        upcoming=[_show_booking(a) for a in reversed(booked) if a.start_time > now],
        past=[_show_booking(a) for a in booked if a.start_time <= now],
        cancelled=[_show_booking(a) for a in found if a.status == AppointmentStatus.CANCELLED],
    )


def _show_booking(appointment: Appointment) -> BookingOut:
    department = appointment.doctor.department
    return BookingOut(
        hospital=department.hospital.name,
        department=department.name,
        doctor_name=plain_doctor_name(appointment.doctor.name),
        speciality=appointment.doctor.speciality,
        start_time=appointment.start_time,
        patient_name=appointment.patient_name,
        patient_phone=appointment.patient_phone,
        status=appointment.status,
    )
