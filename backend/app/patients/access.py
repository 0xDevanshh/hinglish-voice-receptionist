"""Checks the login of every patient request."""

from typing import Annotated

from fastapi import Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_read_session
from app.models import Patient
from app.staff import accounts
from app.staff.access import BACKGROUND_HEADER, check_same_site, read_cookie
from app.staff.errors import NotLoggedIn

PATIENT_COOKIE = "patient_session"


async def find_patient(
    request: Request, session: Annotated[AsyncSession, Depends(get_read_session)]
) -> Patient | None:
    """The logged-in patient, if any. Without a cookie this does not use the database."""
    token = read_cookie(request, PATIENT_COOKIE)
    if not token:
        return None
    active_use = BACKGROUND_HEADER not in request.headers
    return await accounts.find_user(session, token, kind=accounts.PATIENTS, active_use=active_use)


async def require_patient(
    request: Request,
    response: Response,
    patient: Annotated[Patient | None, Depends(find_patient)],
) -> Patient:
    check_same_site(request)
    response.headers["Cache-Control"] = "no-store"  # Private data must never be cached.
    if patient is None:
        raise NotLoggedIn
    return patient


def client_ip(request: Request) -> str:
    """The caller's address, for limiting wrong PINs.

    Uvicorn reads it from X-Forwarded-For only when the request comes from a proxy that
    FORWARDED_ALLOW_IPS trusts, which is this computer by default.
    """
    return request.client.host if request.client else "unknown"


CurrentPatient = Annotated[Patient, Depends(require_patient)]
