"""Staff accounts, and the sessions of both staff and patients.

The two kinds of session work the same way but live in separate tables, so a login of one kind is
never accepted as the other. `kind` chooses the tables. `app/patients/pins.py` checks PINs.

Like the booking service, each function runs in its own transaction.
"""

import hashlib
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Department, Patient, PatientSession, StaffRole, StaffSession, StaffUser
from app.staff.errors import LoginFailed
from app.staff.passwords import check_password_rules, hash_password, verify_password

SESSION_LIFETIME = timedelta(hours=8)  # A working day. After this, staff log in again.
IDLE_LIMIT = timedelta(hours=1)
# Saving the last use on every request would mean a database write each time.
LAST_USED_STEP = timedelta(minutes=5)

# A public login for people who try the demo, such as recruiters. It is not a secret, so the
# account is always a viewer, who sees masked patient details of one department.
DEMO_EMAIL = "test@gmail.com"
DEMO_PASSWORD = "123456789"

_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


@dataclass(frozen=True)
class AccountKind[U: (StaffUser, Patient)]:
    users: type[U]
    sessions: type[StaffSession] | type[PatientSession]


STAFF = AccountKind(StaffUser, StaffSession)
PATIENTS = AccountKind(Patient, PatientSession)


class AccountProblem(Exception):
    """A message for the person who runs the account commands."""


def normalize_email(raw_email: str) -> str:
    return raw_email.strip().lower()


async def create_user(
    session: AsyncSession,
    email: str,
    password: str,
    role: StaffRole,
    *,
    name: str,
    department_id: int,
) -> StaffUser:
    email = _check_new_account(email, password)
    return await _save_user(session, email, password, role, name, department_id)


def _check_new_account(raw_email: str, password: str) -> str:
    email = normalize_email(raw_email)
    if not _EMAIL.fullmatch(email) or len(email) > 254:
        raise AccountProblem("This is not a valid email address.")
    check_password_rules(password, email)
    return email


async def create_demo_viewer(session: AsyncSession, department_id: int) -> StaffUser:
    """The only account that may skip the password rules, which is why its role is fixed."""
    return await _save_user(
        session, DEMO_EMAIL, DEMO_PASSWORD, StaffRole.VIEWER, "Demo Viewer", department_id
    )


def _check_name(raw_name: str) -> str:
    name = " ".join(raw_name.split())
    if not name or len(name) > 100:
        raise AccountProblem("Please type a name of up to 100 characters.")
    return name


async def _save_user(
    session: AsyncSession,
    email: str,
    password: str,
    role: StaffRole,
    name: str,
    department_id: int,
) -> StaffUser:
    name = _check_name(name)
    password_hash = await hash_password(password)
    try:
        async with session.begin():
            department = await _get_department(session, department_id)
            user = StaffUser(
                email=email,
                name=name,
                password_hash=password_hash,
                role=role,
                active=True,
                department=department,
            )
            session.add(user)
    except IntegrityError:
        raise AccountProblem("There is already a user with this email.") from None
    return user


async def _get_department(session: AsyncSession, department_id: int) -> Department:
    department = await session.get(Department, department_id)
    if department is None:
        raise AccountProblem("There is no such department.")
    return department


async def assign_department(
    session: AsyncSession, email: str, department_id: int, *, name: str | None = None
) -> tuple[StaffUser, int]:
    """Move a user to a department, and log them out everywhere. Return how many logins ended.

    A user from before departments existed has no name, so they need one here.
    """
    async with session.begin():
        user = await session.scalar(
            select(StaffUser)
            .where(StaffUser.email == normalize_email(email))
            .with_for_update(of=StaffUser)
        )
        if user is None:
            raise AccountProblem("There is no user with this email.")
        if name or not user.name:
            user.name = _check_name(name or "")
        user.department = await _get_department(session, department_id)
        ended = await session.execute(delete(StaffSession).where(StaffSession.user_id == user.id))
        return user, ended.rowcount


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
    hospital_id: int,
    department_id: int,
    old_token: str | None = None,
    now: datetime | None = None,
) -> tuple[StaffUser, str]:
    """Check all four details and start a session. Return the secret token for the cookie.

    A wrong hospital or department is handled like an unknown email, and takes just as long.
    """
    async with session.begin():
        found = await session.scalar(
            select(StaffUser).where(StaffUser.email == normalize_email(email))
        )
        allowed = (
            found is not None
            and found.active
            and found.department is not None
            and found.department.id == department_id
            and found.department.hospital_id == hospital_id
        )
        known_hash = found.password_hash if allowed else None
    matches, new_hash = await verify_password(password, known_hash)
    if not allowed or not matches:
        raise LoginFailed

    async with session.begin():
        # Lock the user and look again: the password may have been reset in the meantime.
        user = await session.scalar(
            select(StaffUser)
            .where(
                StaffUser.id == found.id,
                StaffUser.active,
                StaffUser.password_hash == known_hash,
                StaffUser.department_id == department_id,
            )
            .with_for_update(of=StaffUser)
            .execution_options(populate_existing=True)
        )
        if user is None:
            raise LoginFailed
        if new_hash:
            user.password_hash = new_hash
        token = await start_session(session, user.id, old_token=old_token, now=now)
    return user, token


async def start_session(
    session: AsyncSession,
    user_id: int,
    *,
    kind: AccountKind = STAFF,
    old_token: str | None = None,
    now: datetime | None = None,
) -> str:
    """Save a new login, inside the caller's transaction. Return the token for the cookie."""
    now = now or datetime.now(UTC)
    token = secrets.token_urlsafe(32)
    # A new login replaces the one in this browser, and old rows are cleaned up.
    await session.execute(
        delete(kind.sessions).where(
            or_(
                kind.sessions.expires_at <= now,
                kind.sessions.token_hash == hash_token(old_token or ""),
            )
        )
    )
    session.add(
        kind.sessions(
            token_hash=hash_token(token),
            user_id=user_id,
            last_used_at=now,
            expires_at=now + SESSION_LIFETIME,
        )
    )
    return token


async def find_user[U: (StaffUser, Patient)](
    session: AsyncSession,
    token: str,
    *,
    kind: AccountKind[U] = STAFF,
    active_use: bool = True,
    now: datetime | None = None,
) -> U | None:
    """Return the logged-in user. Automatic refreshes do not count as active use."""
    now = now or datetime.now(UTC)
    token_hash = hash_token(token)
    staff = kind is STAFF
    async with session.begin():
        row = (
            await session.execute(
                select(kind.users, kind.sessions.last_used_at)
                .join(kind.sessions, kind.sessions.user_id == kind.users.id)
                .where(
                    kind.sessions.token_hash == token_hash,
                    kind.sessions.expires_at > now,
                    kind.sessions.last_used_at > now - IDLE_LIMIT,
                    *([StaffUser.active, StaffUser.department_id.is_not(None)] if staff else []),
                )
                .execution_options(populate_existing=True)
            )
        ).one_or_none()
        if row is None:
            return None
        user, last_used_at = row
        if active_use and now - last_used_at > LAST_USED_STEP:
            await session.execute(
                update(kind.sessions)
                .where(kind.sessions.token_hash == token_hash)
                .values(last_used_at=now)
            )
    return user


async def log_out(session: AsyncSession, token: str, *, kind: AccountKind = STAFF) -> None:
    async with session.begin():
        await session.execute(
            delete(kind.sessions).where(kind.sessions.token_hash == hash_token(token))
        )


def hash_token(token: str) -> str:
    """The token is long and random, so a fast hash is enough here, unlike for a password."""
    return hashlib.sha256(token.encode()).hexdigest()
