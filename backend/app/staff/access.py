"""Checks every dashboard request: the login, the role and where the request came from."""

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


def cookie_name() -> str:
    """Browsers accept a __Host- cookie only over HTTPS and only for this exact website."""
    production = get_settings().environment == "production"
    return "__Host-staff_session" if production else "staff_session"


def check_same_site(request: Request) -> None:
    """Stop other websites from using a staff member's login (CSRF).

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
    """Any logged-in user."""
    check_same_site(request)
    response.headers["Cache-Control"] = "no-store"  # Private data must never be cached.
    token = request.cookies.get(cookie_name())
    active_use = BACKGROUND_HEADER not in request.headers
    user = await accounts.find_user(session, token, active_use=active_use) if token else None
    if user is None:
        raise NotLoggedIn
    return user


CurrentUser = Annotated[StaffUser, Depends(require_user)]


async def require_staff(user: CurrentUser) -> StaffUser:
    """Only users who may change appointments and see patient details."""
    if user.role != StaffRole.STAFF:
        raise NotAllowed
    return user


CurrentStaff = Annotated[StaffUser, Depends(require_staff)]
