"""HTTP endpoints for booking. Phone numbers go in request bodies, never in URLs."""

import logging
import uuid
from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.booking import service
from app.booking.errors import (
    AppointmentNotActive,
    AppointmentNotFound,
    BookingError,
    DoctorInactive,
    DoctorNotFound,
    SlotUnavailable,
)
from app.database import DatabaseNotConfigured, get_session

logger = logging.getLogger(__name__)
router = APIRouter()

# Every other booking error means the request itself is not valid (422).
ERROR_STATUS: dict[type[BookingError], int] = {
    DoctorNotFound: 404,
    AppointmentNotFound: 404,
    DoctorInactive: 409,
    AppointmentNotActive: 409,
    SlotUnavailable: 409,
}

Session = Annotated[AsyncSession, Depends(get_session)]
DoctorId = Annotated[int, Field(ge=1, le=2_147_483_647)]
ClinicDatetime = Annotated[
    datetime, AfterValidator(lambda value: value.astimezone(service.CLINIC_TIMEZONE))
]


class DoctorOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    speciality: str


class FreeSlotsOut(BaseModel):
    doctor_id: int
    date: date
    slots: list[ClinicDatetime]


class AppointmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    doctor: DoctorOut
    patient_name: str
    start_time: ClinicDatetime
    status: str
    created_at: ClinicDatetime
    updated_at: ClinicDatetime


class PatientPhoneIn(BaseModel):
    patient_phone: str


class BookIn(PatientPhoneIn):
    doctor_id: DoctorId
    patient_name: str
    start_time: AwareDatetime


class RescheduleIn(PatientPhoneIn):
    new_start_time: AwareDatetime


@router.get("/doctors", response_model=list[DoctorOut])
async def list_doctors(session: Session):
    return await service.list_doctors(session)


@router.get("/doctors/{doctor_id}/slots")
async def get_free_slots(doctor_id: DoctorId, date: date, session: Session) -> FreeSlotsOut:
    slots = await service.get_free_slots(session, doctor_id, date)
    return FreeSlotsOut(doctor_id=doctor_id, date=date, slots=slots)


@router.post("/appointments", status_code=201, response_model=AppointmentOut)
async def book_appointment(body: BookIn, session: Session):
    return await service.book_appointment(session, **body.model_dump())


@router.post("/appointments/lookup", response_model=list[AppointmentOut])
async def find_upcoming_appointments(body: PatientPhoneIn, session: Session):
    return await service.find_upcoming_appointments(session, body.patient_phone)


@router.post("/appointments/{appointment_id}/reschedule", response_model=AppointmentOut)
async def reschedule_appointment(appointment_id: uuid.UUID, body: RescheduleIn, session: Session):
    return await service.reschedule_appointment(
        session, appointment_id=appointment_id, **body.model_dump()
    )


@router.post("/appointments/{appointment_id}/cancel", response_model=AppointmentOut)
async def cancel_appointment(appointment_id: uuid.UUID, body: PatientPhoneIn, session: Session):
    return await service.cancel_appointment(
        session, appointment_id=appointment_id, **body.model_dump()
    )


def handle_booking_error(_: Request, error: BookingError) -> JSONResponse:
    return JSONResponse(
        status_code=ERROR_STATUS.get(type(error), 422),
        content={"error": error.code, "message": error.message},
    )


def handle_database_error(_: Request, error: Exception) -> JSONResponse:
    # Log only the error type: database messages can contain patient or connection details.
    cause = getattr(error, "orig", None) or error
    logger.error("Database error: %s", type(cause).__name__)
    return JSONResponse(
        status_code=503,
        content={
            "error": "database_unavailable",
            "message": "We could not confirm this request. "
            "Check the patient's appointments before trying again.",
        },
    )


def add_booking_api(app: FastAPI) -> None:
    app.include_router(router)
    app.add_exception_handler(BookingError, handle_booking_error)
    app.add_exception_handler(SQLAlchemyError, handle_database_error)
    app.add_exception_handler(DatabaseNotConfigured, handle_database_error)
