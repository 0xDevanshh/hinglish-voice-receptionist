"""Checks every staff request: the login, the role and where the request came from.

The returned user also holds the department, which limits everything they can see or change.

The cookie and CSRF helpers are also used for patients."""

from datetime import timedelta
from typing import Annotated

from fastapi import Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import get_read_session
from app.models import StaffRole, StaffUser
from app.staff import accounts
from app.staff.errors import CrossSiteRequest, NotAllowed, NotLoggedIn

CSRF_HEADER = "X-Dashboard-Request"
BACKGROUND_HEADER = "X-Background-Refresh"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


STAFF_COOKIE = "staff_session"


def cookie_name(name: str) -> str:
    """Browsers accept a __Host- cookie only over HTTPS and only for this exact website."""
    return f"__Host-{name}" if _is_production() else name


def read_cookie(request: Request, name: str) -> str | None:
    return request.cookies.get(cookie_name(name))


def set_cookie(response: Response, name: str, value: str, lifetime: timedelta) -> None:
    """A secret cookie that JavaScript cannot read and other websites cannot use to post."""
    response.headers["Cache-Control"] = "no-store"
    response.set_cookie(
        cookie_name(name),
        value,
        max_age=int(lifetime.total_seconds()),
        path="/",
        httponly=True,
        samesite="lax",
        secure=_is_production(),
    )


def delete_cookie(response: Response, name: str) -> None:
    response.headers["Cache-Control"] = "no-store"
    response.delete_cookie(
        cookie_name(name), path="/", httponly=True, samesite="lax", secure=_is_production()
    )


def _is_production() -> bool:
    return get_settings().environment == "production"


def check_same_site(request: Request) -> None:
    """Stop other websites from using someone's login (CSRF).

    Browsers always send the real Origin with these requests, and another website cannot add
    our own header without permission from CORS. SameSite=Lax on the cookie is a third layer.
    """
    if request.method in SAFE_METHODS:
        return
    if (
        request.headers.get("origin") not in get_settings().cors_origins
        or CSRF_HEADER not in request.headers
    ):
        raise CrossSiteRequest


async def require_user(
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_read_session)],
) -> StaffUser:
    """Any logged-in user. They always have a department."""
    check_same_site(request)
    response.headers["Cache-Control"] = "no-store"  # Private data must never be cached.
    token = read_cookie(request, STAFF_COOKIE)
    active_use = BACKGROUND_HEADER not in request.headers
    user = await accounts.find_user(session, token, active_use=active_use) if token else None
    if user is None:
        raise NotLoggedIn
    return user


CurrentUser = Annotated[StaffUser, Depends(require_user)]


async def require_staff(user: CurrentUser) -> StaffUser:
    """Only users who may change appointments and see full patient details."""
    if user.role != StaffRole.STAFF:
        raise NotAllowed
    return user


CurrentStaff = Annotated[StaffUser, Depends(require_staff)]
