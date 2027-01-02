"""Create a dashboard user, or reset a password:

uv run python -m app.staff.users create --role staff
uv run python -m app.staff.users create --role viewer
uv run python -m app.staff.users reset-password
uv run python -m app.staff.users create-demo

`create` and `reset-password` ask for the email and then for the password, which stays hidden while
you type. The last one creates the public, read-only demo login.
"""

import argparse
import asyncio
import getpass
import sys

from sqlalchemy.ext.asyncio import AsyncSession

from app.database import close_engine, get_engine
from app.models import StaffRole
from app.redaction import install as hide_secrets
from app.staff import accounts
from app.staff.accounts import AccountProblem
from app.staff.passwords import MIN_PASSWORD_LENGTH, PasswordNotAllowed


def ask_for_password() -> str:
    if not sys.stdin.isatty():
        # Python would show the password while it is typed, or read it from a file.
        raise AccountProblem("Run this command yourself in a terminal.")
    password = getpass.getpass(f"Password (at least {MIN_PASSWORD_LENGTH} characters, hidden): ")
    if getpass.getpass("Type it again: ") != password:
        raise AccountProblem("The two passwords are not the same. Nothing was changed.")
    return password


async def run(command: str, role: str | None) -> str:
    if command == "create-demo":
        try:
            async with AsyncSession(get_engine(), expire_on_commit=False) as session:
                user = await accounts.create_demo_viewer(session)
                return f"Created the demo login as a {user.role} user."
        finally:
            await close_engine()
    email = input("Email: ")
    password = ask_for_password()
    try:
        async with AsyncSession(get_engine(), expire_on_commit=False) as session:
            if command == "create":
                user = await accounts.create_user(session, email, password, StaffRole(role))
                return f"Created a {user.role} user."
            ended = await accounts.reset_password(session, email, password)
            return f"The password was changed, and {ended} open login(s) were ended."
    finally:
        await close_engine()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create", help="create a user")
    create.add_argument("--role", required=True, choices=[role.value for role in StaffRole])
    commands.add_parser("reset-password", help="change a password and log the user out everywhere")
    commands.add_parser("create-demo", help="create the public, read-only demo login")
    args = parser.parse_args()
    try:
        print(asyncio.run(run(args.command, getattr(args, "role", None))))
    except (AccountProblem, PasswordNotAllowed) as problem:
        raise SystemExit(f"Not done: {problem}") from None
    except KeyboardInterrupt:
        raise SystemExit("\nStopped. Nothing was changed.") from None


if __name__ == "__main__":
    hide_secrets()
    main()
