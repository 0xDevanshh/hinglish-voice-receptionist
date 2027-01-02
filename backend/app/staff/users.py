"""Create a dashboard user, move one to a department, or reset a password:

uv run python -m app.staff.users create
uv run python -m app.staff.users assign
uv run python -m app.staff.users reset-password
uv run python -m app.staff.users create-demo

Each one asks for what it needs. A password stays hidden while you type it. The last one creates
the public, read-only demo login.
"""

import argparse
import asyncio
import getpass
import sys

from sqlalchemy.ext.asyncio import AsyncSession

from app.booking import service
from app.database import close_engine, get_engine
from app.models import Department, StaffRole
from app.redaction import install as hide_secrets
from app.staff import accounts
from app.staff.accounts import AccountProblem
from app.staff.passwords import MIN_PASSWORD_LENGTH, PasswordNotAllowed

COMMANDS = {
    "create": "create a user",
    "assign": "move a user to a department and log them out everywhere",
    "reset-password": "change a password and log the user out everywhere",
    "create-demo": "create the public, read-only demo login",
}


def ask_for_password() -> str:
    password = getpass.getpass(f"Password (at least {MIN_PASSWORD_LENGTH} characters, hidden): ")
    if getpass.getpass("Type it again: ") != password:
        raise AccountProblem("The two passwords are not the same. Nothing was changed.")
    return password


def choose(title: str, names: list[str]) -> int:
    """Show a numbered list and return the position of the chosen name."""
    print(f"{title}:")
    for number, name in enumerate(names, start=1):
        print(f"  {number}. {name}")
    answer = input(f"Type a number from 1 to {len(names)}: ").strip()
    if not (answer.isascii() and answer.isdigit() and 1 <= int(answer) <= len(names)):
        raise AccountProblem("That number is not in the list. Nothing was changed.")
    return int(answer) - 1


async def ask_for_department(session: AsyncSession) -> Department:
    departments = await service.list_departments(session)
    if not departments:
        raise AccountProblem("There are no hospitals yet. Run: uv run python -m app.seed")
    hospitals = list(dict.fromkeys(department.hospital.name for department in departments))
    hospital = hospitals[choose("Hospital", hospitals)]
    departments = [d for d in departments if d.hospital.name == hospital]
    return departments[choose("Department", [d.name for d in departments])]


async def run(command: str) -> str:
    if not sys.stdin.isatty():
        # Python would show the password while it is typed, or read it from a file.
        raise AccountProblem("Run this command yourself in a terminal.")
    try:
        async with AsyncSession(get_engine(), expire_on_commit=False) as session:
            return await _run(command, session)
    finally:
        await close_engine()


async def _run(command: str, session: AsyncSession) -> str:
    if command == "create-demo":
        department = await ask_for_department(session)
        user = await accounts.create_demo_viewer(session, department.id)
        return f"Created the demo login as a {user.role} user in {_place(department)}."
    if command == "reset-password":
        ended = await accounts.reset_password(session, input("Email: "), ask_for_password())
        return f"The password was changed, and {ended} open login(s) were ended."
    if command == "assign":
        email = input("Email: ")
        name = input("Full name (press Enter to keep the saved one): ").strip()
        department = await ask_for_department(session)
        user, ended = await accounts.assign_department(
            session, email, department.id, name=name or None
        )
        return f"This {user.role} user is now in {_place(department)}. {ended} login(s) ended."
    name, email = input("Full name: "), input("Email: ")
    department = await ask_for_department(session)
    roles = list(StaffRole)
    role = roles[
        choose(
            "Role", [f"{r} ({'can' if r == StaffRole.STAFF else 'cannot'} change)" for r in roles]
        )
    ]
    user = await accounts.create_user(
        session, email, ask_for_password(), role, name=name, department_id=department.id
    )
    return f"Created a {user.role} user in {_place(department)}."


def _place(department: Department) -> str:
    return f"{department.name}, {department.hospital.name}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in COMMANDS.items():
        commands.add_parser(name, help=text)
    args = parser.parse_args()
    try:
        print(asyncio.run(run(args.command)))
    except (AccountProblem, PasswordNotAllowed) as problem:
        raise SystemExit(f"Not done: {problem}") from None
    except (KeyboardInterrupt, EOFError):
        raise SystemExit("\nStopped. Nothing was changed.") from None


if __name__ == "__main__":
    hide_secrets()
    main()
