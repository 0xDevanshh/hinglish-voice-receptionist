"""Patients' 4-digit PINs: the rules, the hash, and the limit on wrong tries.

A PIN is easy to guess, so a hash alone would not protect it: whoever copied the database could
try all 10,000. That is why PIN_SECRET, which is not in the database, is mixed in first, and why
wrong tries are counted in the database, for voice calls and the website together.

A plain PIN is never stored, logged or put in an error. Like the booking service, each function
runs in its own transactions.
"""

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from ipaddress import IPv6Address, ip_address

from sqlalchemy import case, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.booking.errors import AppointmentNotFound
from app.config import get_settings
from app.models import (
    Appointment,
    AppointmentAction,
    AppointmentEvent,
    AppointmentSource,
    Patient,
    PatientSession,
    PinAttempts,
)
from app.staff import accounts
from app.staff.errors import PatientLoginFailed, StaffError, TooManyLogins
from app.staff.passwords import hash_password, verify_password

PIN_DIGITS = 4
MIN_SECRET_LENGTH = 32
TRIES_PER_PHONE = 5
TRIES_PER_IP = 20  # Higher, because a family or an office can share one address
LOCK_TIME = timedelta(minutes=15)
OLD = timedelta(days=1)


class PinNotConfigured(StaffError):
    """PIN_SECRET is missing or too short. Never includes its value."""

    status = 503
    code = "pin_not_configured"
    message = "Patient logins are not available right now."


@dataclass(frozen=True)
class NewPin:
    """This number has no patient yet, so the PIN can be saved with their first booking."""

    pin_hash: str = field(repr=False)


def is_pin(pin: str) -> bool:
    return len(pin) == PIN_DIGITS and pin.isascii() and pin.isdigit()


def is_weak(pin: str) -> bool:
    """True for PINs that people guess first: 1111, 1234, 4321 and 1212."""
    steps = {(int(b) - int(a)) % 10 for a, b in zip(pin, pin[1:], strict=False)}
    return steps in ({0}, {1}, {9}) or pin[:2] == pin[2:]


def is_configured() -> bool:
    return len(get_settings().pin_secret.get_secret_value()) >= MIN_SECRET_LENGTH


async def check_pin(
    session: AsyncSession,
    phone: str,
    pin: str,
    *,
    ip: str,
    allow_new: bool = False,
    now: datetime | None = None,
) -> Patient | NewPin:
    """Return the patient with this number and PIN. With allow_new, an unknown number is fine.

    `phone` must be in our own format. Raises PatientLoginFailed for a wrong PIN and for an
    unknown number alike, and TooManyLogins while the number or the IP address is locked.
    """
    now = now or datetime.now(UTC)
    phone_key, ip_key = _key("phone", phone), _key("ip", _network(ip))
    # Counted before the PIN is checked, so many requests at once cannot get extra tries.
    async with session.begin():
        await session.execute(delete(PinAttempts).where(PinAttempts.last_failed_at < now - OLD))
        locked_until = await _count_try(session, ip_key, TRIES_PER_IP, now)
        if not locked_until:
            locked_until = await _count_try(session, phone_key, TRIES_PER_PHONE, now)
        patient = await session.scalar(
            select(Patient).where(Patient.phone == phone).execution_options(populate_existing=True)
        )
        pin_hash = patient.pin_hash if patient else None
    if locked_until:
        raise TooManyLogins(retry_after=int((locked_until - now).total_seconds()) + 1)

    if patient is None and allow_new:
        new = NewPin(await hash_pin(pin))
        # Still counts for the IP address, which limits searching for registered numbers.
        async with session.begin():
            await _forget_tries(session, phone_key)
        return new
    matches, _ = await verify_password(_with_secret(pin), pin_hash)
    if patient is None or not matches:
        raise PatientLoginFailed
    async with session.begin():
        await _forget_tries(session, phone_key)
        await session.execute(
            update(PinAttempts)
            .where(PinAttempts.key == ip_key)
            .values(failures=func.greatest(PinAttempts.failures - 1, 0), locked_until=None)
        )
    return patient


async def log_in(
    session: AsyncSession,
    phone: str,
    pin: str,
    *,
    ip: str,
    old_token: str | None = None,
    now: datetime | None = None,
) -> tuple[Patient, str]:
    """Check the PIN and start a session. Return the secret token for the cookie."""
    found = await check_pin(session, phone, pin, ip=ip, now=now)
    checked_hash = found.pin_hash
    async with session.begin():
        # Lock the patient and look again: staff may have reset the PIN in the meantime.
        patient = await session.scalar(
            select(Patient)
            .where(Patient.id == found.id, Patient.pin_hash == checked_hash)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if patient is None:
            raise PatientLoginFailed
        token = await accounts.start_session(
            session, patient.id, kind=accounts.PATIENTS, old_token=old_token, now=now
        )
    return patient, token


async def reset_pin(session: AsyncSession, appointment_id: uuid.UUID, *, staff_user_id: int) -> str:
    """Give the patient of this appointment a new random PIN, and return it once.

    Also ends their logins and unlocks their number. The history records who did it, not the PIN.
    """
    pin = _random_pin()
    pin_hash = await hash_pin(pin)
    async with session.begin():
        patient = await session.scalar(
            select(Patient)
            .join(Appointment, Appointment.patient_id == Patient.id)
            .where(Appointment.id == appointment_id)
            .with_for_update(of=Patient)
        )
        if patient is None:
            raise AppointmentNotFound
        patient.pin_hash = pin_hash
        await session.execute(delete(PatientSession).where(PatientSession.user_id == patient.id))
        await _forget_tries(session, _key("phone", patient.phone))
        session.add(
            AppointmentEvent(
                appointment_id=appointment_id,
                action=AppointmentAction.PIN_RESET,
                actor=AppointmentSource.STAFF,
                staff_user_id=staff_user_id,
            )
        )
    return pin


def _random_pin() -> str:
    while is_weak(pin := f"{secrets.randbelow(10**PIN_DIGITS):0{PIN_DIGITS}}"):
        pass
    return pin


def _with_secret(pin: str) -> str:
    return _keyed_hash(f"pin:{pin}")


async def hash_pin(pin: str) -> str:
    """Argon2id with a random salt, so two patients with the same PIN have different hashes."""
    return await hash_password(_with_secret(pin))


def _key(kind: str, value: str) -> str:
    """So that the table of tries holds no phone numbers or IP addresses."""
    return _keyed_hash(f"{kind}:{value}")


def _keyed_hash(text: str) -> str:
    if not is_configured():
        raise PinNotConfigured
    secret = get_settings().pin_secret.get_secret_value()
    return hmac.new(secret.encode(), text.encode(), hashlib.sha256).hexdigest()


def _network(ip: str) -> str:
    """One home usually has a whole /64 of IPv6 addresses, so those count as one."""
    try:
        address = ip_address(ip)
    except ValueError:
        return "unknown"
    if isinstance(address, IPv6Address):
        if address.ipv4_mapped:
            return str(address.ipv4_mapped)
        return f"{address.packed[:8].hex()}::/64"
    return str(address)


async def _count_try(session: AsyncSession, key: str, limit: int, now: datetime) -> datetime | None:
    """Count one more try. If the key is locked, count nothing and return when the lock ends."""
    failures = case(
        (
            or_(PinAttempts.locked_until <= now, PinAttempts.last_failed_at <= now - LOCK_TIME),
            1,
        ),
        else_=PinAttempts.failures + 1,
    )
    counted = await session.scalar(
        insert(PinAttempts)
        .values(key=key, failures=1, last_failed_at=now)
        .on_conflict_do_update(
            index_elements=[PinAttempts.key],
            set_={
                "failures": failures,
                "last_failed_at": now,
                "locked_until": case((failures >= limit, now + LOCK_TIME), else_=None),
            },
            where=or_(PinAttempts.locked_until.is_(None), PinAttempts.locked_until <= now),
        )
        .returning(PinAttempts.key)
    )
    if counted:
        return None
    return await session.scalar(select(PinAttempts.locked_until).where(PinAttempts.key == key))


async def _forget_tries(session: AsyncSession, key: str) -> None:
    await session.execute(delete(PinAttempts).where(PinAttempts.key == key))
