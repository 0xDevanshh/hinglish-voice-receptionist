"""Staff log in, log out, and see who is logged in."""

import logging
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session
from app.models import StaffUser
from app.staff import accounts
from app.staff.access import (
    STAFF_COOKIE,
    CurrentUser,
    check_same_site,
    delete_cookie,
    read_cookie,
    set_cookie,
)
from app.staff.errors import StaffError, TooManyLogins
from app.staff.limits import LoginLimiter

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["login"])

Session = Annotated[AsyncSession, Depends(get_session)]


@lru_cache
def get_login_limiter() -> LoginLimiter:
    return LoginLimiter()


Id = Annotated[int, Field(ge=1, le=2_147_483_647)]


class LoginIn(BaseModel):
    hospital_id: Id
    department_id: Id
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class UserOut(BaseModel):
    name: str
    email: str
    role: str
    hospital: str
    department: str


def _show_user(user: StaffUser) -> UserOut:
    return UserOut(
        name=user.name or user.email,
        email=user.email,
        role=user.role,
        hospital=user.department.hospital.name,
        department=user.department.name,
    )


@router.post("/login", dependencies=[Depends(check_same_site)])
async def log_in(
    body: LoginIn,
    request: Request,
    response: Response,
    session: Session,
    limiter: Annotated[LoginLimiter, Depends(get_login_limiter)],
) -> UserOut:
    email = accounts.normalize_email(body.email)
    try:
        limiter.count(email)
        user, token = await accounts.log_in(
            session,
            email,
            body.password,
            hospital_id=body.hospital_id,
            department_id=body.department_id,
            old_token=read_cookie(request, STAFF_COOKIE),
        )
    except StaffError as error:
        logger.info("login outcome=%s", error.code)
        raise
    limiter.succeeded(email)
    logger.info("login outcome=ok")
    set_cookie(response, STAFF_COOKIE, token, accounts.SESSION_LIFETIME)
    return _show_user(user)


@router.post("/logout", status_code=204, dependencies=[Depends(check_same_site)])
async def log_out(request: Request, session: Session) -> Response:
    if token := read_cookie(request, STAFF_COOKIE):
        await accounts.log_out(session, token)
    response = Response(status_code=204)
    delete_cookie(response, STAFF_COOKIE)
    return response


@router.get("/me")
async def who_am_i(user: CurrentUser) -> UserOut:
    return _show_user(user)


def handle_staff_error(_: Request, error: StaffError) -> JSONResponse:
    headers = {"Cache-Control": "no-store"}
    if isinstance(error, TooManyLogins):
        headers["Retry-After"] = str(error.retry_after)
    return JSONResponse(
        status_code=error.status,
        content={"error": error.code, "message": error.message},
        headers=headers,
    )
