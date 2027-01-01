"""Slows down password guessing. Kept in memory, which is enough for one backend process."""

import time
from collections import deque
from collections.abc import Callable

from app.staff.errors import TooManyLogins

ATTEMPTS_PER_EMAIL, EMAIL_WINDOW = 5, 15 * 60
ATTEMPTS_IN_TOTAL, TOTAL_WINDOW = 30, 60


class LoginLimiter:
    """Counts attempts before the password is checked, so parallel requests cannot get around it.

    There is no limit by IP address: behind a proxy the address can be faked or shared.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._by_email: dict[str, deque[float]] = {}
        self._total: deque[float] = deque()

    def count(self, email: str) -> None:
        now = self._clock()
        self._by_email = {
            key: times for key, times in self._by_email.items() if times[-1] > now - EMAIL_WINDOW
        }
        attempts = self._by_email.get(email, deque())
        _check(attempts, ATTEMPTS_PER_EMAIL, EMAIL_WINDOW, now)
        _check(self._total, ATTEMPTS_IN_TOTAL, TOTAL_WINDOW, now)
        attempts.append(now)
        self._by_email[email] = attempts
        self._total.append(now)

    def succeeded(self, email: str) -> None:
        self._by_email.pop(email, None)


def _check(attempts: deque[float], limit: int, window: float, now: float) -> None:
    while attempts and attempts[0] <= now - window:
        attempts.popleft()
    if len(attempts) >= limit:
        raise TooManyLogins(retry_after=int(attempts[0] + window - now) + 1)
