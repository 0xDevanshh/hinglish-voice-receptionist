"""Give a patient a new random PIN: uv run python -m app.patients.reset_pin

Only the clinic's owner runs this, because a PIN opens a patient's bookings at every hospital.
Check who the patient is first. The PIN is shown once and is saved only as a hash.
"""

import asyncio
import sys

from sqlalchemy.ext.asyncio import AsyncSession

from app.booking.errors import InvalidPhoneNumber
from app.booking.validation import normalize_phone
from app.database import close_engine, get_engine
from app.patients import pins
from app.patients.pins import PinNotConfigured
from app.redaction import install as hide_secrets
from app.staff.accounts import AccountProblem


async def run() -> str:
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        # Otherwise the new PIN could end up in a file.
        raise AccountProblem("Run this command yourself in a terminal.")
    try:
        phone = normalize_phone(input("Patient's mobile number: "))
    except InvalidPhoneNumber as error:
        raise AccountProblem(error.message) from None
    if input("Did you check who the patient is? Type yes to continue: ").strip().lower() != "yes":
        raise AccountProblem("Nothing was changed.")
    try:
        async with AsyncSession(get_engine(), expire_on_commit=False) as session:
            return await pins.reset_pin(session, phone)
    finally:
        await close_engine()


def main() -> None:
    try:
        pin = asyncio.run(run())
    except (AccountProblem, PinNotConfigured) as problem:
        raise SystemExit(f"Not done: {getattr(problem, 'message', problem)}") from None
    except (KeyboardInterrupt, EOFError):
        raise SystemExit("\nStopped. Nothing was changed.") from None
    print(f"The new PIN is {pin}. It is shown only now. The patient's open logins were ended.")


if __name__ == "__main__":
    hide_secrets()
    main()
