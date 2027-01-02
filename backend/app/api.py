"""HTTP endpoints for the staff dashboard. Every one needs a login.

A user sees and changes only their own department. It always comes from `user.department_id`, which
is part of the login, and never from the request. Anything in another department looks as if it
did not exist.

Phone numbers go in request bodies, never in URLs, because URLs end up in logs and history.
Patients do not use these endpoints. They book by voice, and see their own appointments through
`app/patients/api.py`.
"""

import logging
import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import AwareDatetime, BaseModel, Field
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
from app.booking.service import Actor, StaffAccess
from app.database import DatabaseNotConfigured, get_read_session, get_session
from app.models import AppointmentSource, AppointmentStatus, StaffUser
from app.staff import reports
from app.staff.access import CurrentStaff, CurrentUser
from app.staff.errors import StaffError
from app.staff.login_api import handle_staff_error
from app.staff.login_api import router as login_router
from app.staff.present import (
    AppointmentOut,
    AppointmentPageOut,
    ClinicDatetime,
    DoctorOut,
    DoctorOverviewOut,
    EventPageOut,
    SummaryOut,
    show_appointment,
    show_doctor,
    show_doctor_overview,
    show_event,
    show_summary,
)

logger = logging.getLogger(__name__)
router = APIRouter(tags=["dashboard"])

# Every other booking error means the request itself is not valid (422).
ERROR_STATUS: dict[type[BookingError], int] = {
    DoctorNotFound: 404,
    AppointmentNotFound: 404,
    DoctorInactive: 409,
    AppointmentNotActive: 409,
    SlotUnavailable: 409,
}

Session = Annotated[AsyncSession, Depends(get_session)]
ReadSession = Annotated[AsyncSession, Depends(get_read_session)]
DoctorId = Annotated[int, Field(ge=1, le=2_147_483_647)]
PageNumber = Annotated[int, Field(ge=1, le=10_000)]


class FreeSlotsOut(BaseModel):
    doctor_id: int
    date: date
    slots: list[ClinicDatetime]


class PhoneSearchIn(BaseModel):
    patient_phone: str = Field(max_length=30)
    doctor_id: DoctorId | None = None
    status: AppointmentStatus | None = None
    page: PageNumber = 1


class BookIn(BaseModel):
    doctor_id: DoctorId
    patient_name: str = Field(max_length=200)
    patient_phone: str = Field(max_length=30)
    start_time: AwareDatetime


class RescheduleIn(BaseModel):
    new_start_time: AwareDatetime


# Any logged-in user. Viewers get masked patient details, and cannot change anything.


@router.get("/dashboard/summary")
async def get_summary(user: CurrentUser, session: ReadSession) -> SummaryOut:
    return show_summary(await reports.get_summary(session, user.department_id), user)


@router.get("/dashboard/doctors")
async def get_doctor_overviews(user: CurrentUser, session: ReadSession) -> list[DoctorOverviewOut]:
    doctors = await reports.get_doctors(session, user.department_id)
    return [show_doctor_overview(doctor) for doctor in doctors]


@router.get("/dashboard/activity")
async def get_activity(
    user: CurrentUser, session: ReadSession, page: PageNumber = 1
) -> EventPageOut:
    events = await reports.list_events(session, user.department_id, page=page)
    return EventPageOut(
        items=[show_event(event, user) for event in events.items],
        total=events.total,
        page=page,
        page_size=reports.PAGE_SIZE,
    )


@router.get("/doctors")
async def list_doctors(user: CurrentUser, session: ReadSession) -> list[DoctorOut]:
    doctors = await service.list_doctors(session, user.department_id)
    return [show_doctor(doctor) for doctor in doctors]


@router.get("/doctors/{doctor_id}/slots")
async def get_free_slots(
    user: CurrentUser, doctor_id: DoctorId, date: date, session: ReadSession
) -> FreeSlotsOut:
    slots = await service.get_free_slots(session, doctor_id, date, department_id=user.department_id)
    return FreeSlotsOut(doctor_id=doctor_id, date=date, slots=slots)


@router.get("/appointments")
async def list_appointments(
    user: CurrentUser,
    session: ReadSession,
    day: date,
    doctor_id: Annotated[DoctorId | None, Query()] = None,
    status: AppointmentStatus | None = None,
    page: PageNumber = 1,
) -> AppointmentPageOut:
    found = await reports.list_appointments(
        session, user.department_id, day=day, doctor_id=doctor_id, status=status, page=page
    )
    return _show_page(found, user, page)


# Staff only


@router.post("/appointments/search")
async def search_by_phone(
    body: PhoneSearchIn, user: CurrentStaff, session: ReadSession
) -> AppointmentPageOut:
    """Staff only, because it is used to manage a patient's appointments."""
    found = await reports.list_appointments(
        session,
        user.department_id,
        phone=body.patient_phone,
        doctor_id=body.doctor_id,
        status=body.status,
        page=body.page,
    )
    return _show_page(found, user, body.page)


@router.post("/appointments", status_code=201)
async def book_appointment(body: BookIn, user: CurrentStaff, session: Session) -> AppointmentOut:
    appointment = await service.book_appointment(
        session, **body.model_dump(), department_id=user.department_id, by=_actor(user)
    )
    return show_appointment(appointment, user)


@router.post("/appointments/{appointment_id}/reschedule")
async def reschedule_appointment(
    appointment_id: uuid.UUID, body: RescheduleIn, user: CurrentStaff, session: Session
) -> AppointmentOut:
    appointment = await service.reschedule_appointment(
        session,
        appointment_id=appointment_id,
        owner=StaffAccess(user.department_id),
        new_start_time=body.new_start_time,
        by=_actor(user),
    )
    return show_appointment(appointment, user)


@router.post("/appointments/{appointment_id}/cancel")
async def cancel_appointment(
    appointment_id: uuid.UUID, user: CurrentStaff, session: Session
) -> AppointmentOut:
    appointment = await service.cancel_appointment(
        session,
        appointment_id=appointment_id,
        owner=StaffAccess(user.department_id),
        by=_actor(user),
    )
    return show_appointment(appointment, user)


def _actor(user: StaffUser) -> Actor:
    return Actor(AppointmentSource.STAFF, user.id)


def _show_page(found: reports.Page, user: StaffUser, page: int) -> AppointmentPageOut:
    return AppointmentPageOut(
        items=[show_appointment(appointment, user) for appointment in found.items],
        total=found.total,
        page=page,
        page_size=reports.PAGE_SIZE,
    )


def handle_booking_error(_: Request, error: BookingError) -> JSONResponse:
    return JSONResponse(
        status_code=ERROR_STATUS.get(type(error), 422),
        content={"error": error.code, "message": error.message},
    )


def handle_invalid_request(_: Request, error: RequestValidationError) -> JSONResponse:
    """FastAPI's own answer repeats what was sent, which could include a password or phone."""
    fields = sorted({str(problem["loc"][-1]) for problem in error.errors()})
    return JSONResponse(
        status_code=422,
        content={
            "error": "invalid_request",
            "message": "Please check the details and try again.",
            "fields": fields,
        },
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


def add_dashboard_api(app: FastAPI) -> None:
    app.include_router(login_router)
    app.include_router(router)
    app.add_exception_handler(StaffError, handle_staff_error)
    app.add_exception_handler(RequestValidationError, handle_invalid_request)
    app.add_exception_handler(BookingError, handle_booking_error)
    app.add_exception_handler(SQLAlchemyError, handle_database_error)
    app.add_exception_handler(DatabaseNotConfigured, handle_database_error)
