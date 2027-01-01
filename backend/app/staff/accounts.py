"""Staff accounts and their sessions.

Like the booking service, each function runs in its own transaction.
"""

import hashlib
import re
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import StaffRole, StaffSession, StaffUser
from app.staff.errors import LoginFailed
from app.staff.passwords import check_password_rules, hash_password, verify_password

SESSION_LIFETIME = timedelta(hours=8)  # A working day. After this, staff log in again.
IDLE_LIMIT = timedelta(hours=1)
# Saving the last use on every request would mean a database write each time.
LAST_USED_STEP = timedelta(minutes=5)

# A public login for people who try the demo, such as recruiters. It is not a secret, so the
# account is always a viewer. It can read patient names and phone numbers, so a database with
# this account must contain fake patients only.
DEMO_EMAIL = "test@gmail.com"
DEMO_PASSWORD = "123456789"

_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


class AccountProblem(Exception):
    """A message for the person who runs the account commands."""


def normalize_email(raw_email: str) -> str:
    return raw_email.strip().lower()


async def create_user(
    session: AsyncSession, email: str, password: str, role: StaffRole
) -> StaffUser:
    email = normalize_email(email)
    if not _EMAIL.fullmatch(email) or len(email) > 254:
        raise AccountProblem("This is not a valid email address.")
    check_password_rules(password, email)
    return await _save_user(session, email, password, role)


async def create_demo_viewer(session: AsyncSession) -> StaffUser:
    """The only account that may skip the password rules, which is why its role is fixed."""
    return await _save_user(session, DEMO_EMAIL, DEMO_PASSWORD, StaffRole.VIEWER)


async def _save_user(
    session: AsyncSession, email: str, password: str, role: StaffRole
) -> StaffUser:
    user = StaffUser(
        email=email, password_hash=await hash_password(password), role=role, active=True
    )
    try:
        async with session.begin():
            session.add(user)
    except IntegrityError:
        raise AccountProblem("There is already a user with this email.") from None
    return user


async def reset_password(session: AsyncSession, email: str, password: str) -> int:
    """Change the password and log the user out everywhere. Return how many logins ended."""
    email = normalize_email(email)
    check_password_rules(password, email)
    password_hash = await hash_password(password)
    async with session.begin():
        user_id = await session.scalar(
            update(StaffUser)
            .where(StaffUser.email == email)
            .values(password_hash=password_hash)
            .returning(StaffUser.id)
        )
        if user_id is None:
            raise AccountProblem("There is no user with this email.")
        ended = await session.execute(delete(StaffSession).where(StaffSession.user_id == user_id))
        return ended.rowcount


async def log_in(
    session: AsyncSession,
    email: str,
    password: str,
    *,
    old_token: str | None = None,
    now: datetime | None = None,
) -> tuple[StaffUser, str]:
    """Check the password and start a session. Return the secret token for the cookie."""
    now = now or datetime.now(UTC)
    async with session.begin():
        found = await session.scalar(
            select(StaffUser).where(StaffUser.email == normalize_email(email))
        )
        known_hash = found.password_hash if found and found.active else None
    matches, new_hash = await verify_password(password, known_hash)
    if not found or not matches:
        raise LoginFailed

    token = secrets.token_urlsafe(32)
    async with session.begin():
        # Lock the user and look again: the password may have been reset in the meantime.
        user = await session.scalar(
            select(StaffUser)
            .where(
                StaffUser.id == found.id,
                StaffUser.active,
                StaffUser.password_hash == known_hash,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if user is None:
            raise LoginFailed
        if new_hash:
            user.password_hash = new_hash
        # A new login replaces the one in this browser, and old rows are cleaned up.
        await session.execute(
            delete(StaffSession).where(
                or_(
                    StaffSession.expires_at <= now,
                    StaffSession.token_hash == _hash_token(old_token or ""),
                )
            )
        )
        session.add(
            StaffSession(
                token_hash=_hash_token(token),
                user_id=user.id,
                last_used_at=now,
                expires_at=now + SESSION_LIFETIME,
            )
        )
    return user, token


async def find_user(
    session: AsyncSession, token: str, *, active_use: bool = True, now: datetime | None = None
) -> StaffUser | None:
    """Return the logged-in user. Automatic refreshes do not count as active use."""
    now = now or datetime.now(UTC)
    token_hash = _hash_token(token)
    async with session.begin():
        row = (
            await session.execute(
                select(StaffUser, StaffSession.last_used_at)
                .join(StaffSession, StaffSession.user_id == StaffUser.id)
                .where(
                    StaffSession.token_hash == token_hash,
                    StaffSession.expires_at > now,
                    StaffSession.last_used_at > now - IDLE_LIMIT,
                    StaffUser.active,
                )
                .execution_options(populate_existing=True)
            )
        ).one_or_none()
        if row is None:
            return None
        user, last_used_at = row
        if active_use and now - last_used_at > LAST_USED_STEP:
            await session.execute(
                update(StaffSession)
                .where(StaffSession.token_hash == token_hash)
                .values(last_used_at=now)
            )
    return user


async def log_out(session: AsyncSession, token: str) -> None:
    async with session.begin():
        await session.execute(
            delete(StaffSession).where(StaffSession.token_hash == _hash_token(token))
        )


def _hash_token(token: str) -> str:
    """The token is long and random, so a fast hash is enough here, unlike for a password."""
    return hashlib.sha256(token.encode()).hexdigest()
