"""How many voice calls can start each day, because every call costs money.

The counts are in the database, so restarting the server does not reset them.
"""

from datetime import UTC, date, datetime

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.booking.service import CLINIC_TIMEZONE
from app.models import CallCount
from app.patients.pins import address_key

ALL_VISITORS = "all"


class DailyLimitReached(Exception):
    """The message is safe to show to the visitor."""


async def count_call(
    session: AsyncSession,
    ip: str,
    *,
    per_visitor: int,
    in_total: int,
    now: datetime | None = None,
) -> None:
    """Count one call, or raise DailyLimitReached and count nothing.

    A day starts at midnight in India. One visitor means one IP address.
    """
    today = (now or datetime.now(UTC)).astimezone(CLINIC_TIMEZONE).date()
    async with session.begin():
        await session.execute(delete(CallCount).where(CallCount.day < today))
        if not await _add_one(session, today, address_key(ip), per_visitor):
            raise DailyLimitReached(
                f"You can make {per_visitor} calls a day. Please try again tomorrow."
            )
        if not await _add_one(session, today, ALL_VISITORS, in_total):
            raise DailyLimitReached(
                "The receptionist has taken all of today's calls. Please try again tomorrow."
            )


async def _add_one(session: AsyncSession, day: date, key: str, limit: int) -> bool:
    """One statement, so that calls started at the same moment cannot pass the limit."""
    counted = await session.scalar(
        insert(CallCount)
        .values(day=day, key=key, calls=1)
        .on_conflict_do_update(
            index_elements=[CallCount.day, CallCount.key],
            set_={"calls": CallCount.calls + 1},
            where=CallCount.calls < limit,
        )
        .returning(CallCount.calls)
    )
    return counted is not None
