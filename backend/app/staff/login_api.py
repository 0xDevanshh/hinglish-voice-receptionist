"""Log in, log out, and see who is logged in."""

import logging
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import get_session
from app.staff import accounts
from app.staff.access import CurrentUser, check_same_site, cookie_name
from app.staff.errors import StaffError, TooManyLogins
from app.staff.limits import LoginLimiter

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["login"])

Session = Annotated[AsyncSession, Depends(get_session)]


@lru_cache
def get_login_limiter() -> LoginLimiter:
    return LoginLimiter()


class LoginIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    email: str
    role: str


@router.post("/login", response_model=UserOut, dependencies=[Depends(check_same_site)])
async def log_in(
    body: LoginIn,
    request: Request,
    response: Response,
    session: Session,
    limiter: Annotated[LoginLimiter, Depends(get_login_limiter)],
):
    email = accounts.normalize_email(body.email)
    try:
        limiter.count(email)
        user, token = await accounts.log_in(
            session, email, body.password, old_token=request.cookies.get(cookie_name())
        )
    except StaffError as error:
        logger.info("login outcome=%s", error.code)
        raise
    limiter.succeeded(email)
    logger.info("login outcome=ok")
    response.headers["Cache-Control"] = "no-store"
    response.set_cookie(
        cookie_name(),
        token,
        max_age=int(accounts.SESSION_LIFETIME.total_seconds()),
        path="/",
        httponly=True,
        samesite="lax",
        secure=get_settings().environment == "production",
    )
    return user


@router.post("/logout", status_code=204, dependencies=[Depends(check_same_site)])
async def log_out(request: Request, session: Session) -> Response:
    if token := request.cookies.get(cookie_name()):
        await accounts.log_out(session, token)
    response = Response(status_code=204, headers={"Cache-Control": "no-store"})
    response.delete_cookie(
        cookie_name(),
        path="/",
        httponly=True,
        samesite="lax",
        secure=get_settings().environment == "production",
    )
    return response


@router.get("/me", response_model=UserOut)
async def who_am_i(user: CurrentUser):
    return user


def handle_staff_error(_: Request, error: StaffError) -> JSONResponse:
    headers = {"Cache-Control": "no-store"}
    if isinstance(error, TooManyLogins):
        headers["Retry-After"] = str(error.retry_after)
    return JSONResponse(
        status_code=error.status,
        content={"error": error.code, "message": error.message},
        headers=headers,
    )
