"""Password rules and hashing. Plain passwords are never stored or logged."""

from functools import lru_cache

from anyio import CapacityLimiter, to_thread
from pwdlib import PasswordHash

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128

_hasher = PasswordHash.recommended()  # Argon2id
# Hashing is slow on purpose and uses 64 MB each time. It runs in a thread so that it cannot
# interrupt a voice call, and only two at a time so that many logins cannot use up the memory.
_limiter = CapacityLimiter(2)


class PasswordNotAllowed(Exception):
    """The message is safe to show. It never contains the password."""


def check_password_rules(password: str, email: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise PasswordNotAllowed(f"Use at least {MIN_PASSWORD_LENGTH} characters.")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise PasswordNotAllowed(f"Use at most {MAX_PASSWORD_LENGTH} characters.")
    if len(set(password)) < 5:
        raise PasswordNotAllowed("Use more different characters.")
    if email.lower() in password.lower():
        raise PasswordNotAllowed("Do not use the email address in the password.")


async def hash_password(password: str) -> str:
    return await to_thread.run_sync(_hasher.hash, password, limiter=_limiter)


async def verify_password(password: str, password_hash: str | None) -> tuple[bool, str | None]:
    """Return whether it matches, and a new hash if the old one uses outdated settings.

    Without a hash this takes just as long, so the time does not reveal which emails exist.
    """

    def verify() -> tuple[bool, str | None]:
        matches, new_hash = _hasher.verify_and_update(password, password_hash or _dummy_hash())
        return (matches, new_hash) if password_hash else (False, None)

    return await to_thread.run_sync(verify, limiter=_limiter)


@lru_cache
def _dummy_hash() -> str:
    return _hasher.hash("not a real password")
