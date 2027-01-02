"""Login and privacy rules that need no database."""

import subprocess
import sys

import pytest

from app.database import get_read_session, get_session
from app.main import app
from app.staff.errors import TooManyLogins
from app.staff.limits import ATTEMPTS_IN_TOTAL, ATTEMPTS_PER_EMAIL, EMAIL_WINDOW, LoginLimiter
from app.staff.passwords import PasswordNotAllowed, check_password_rules
from tests.dashboard import make_client

# Patients need these, and the login itself. Everything else needs a login.
OPEN = {
    ("get", "/health"),
    ("get", "/public/hospitals"),
    ("post", "/voice/calls"),
    ("post", "/auth/login"),
    ("post", "/auth/logout"),
    ("post", "/patient/auth/login"),
    ("post", "/patient/auth/logout"),
}


def protected_endpoints() -> list[tuple[str, str]]:
    found = {(m, path) for path, item in app.openapi()["paths"].items() for m in item}
    assert OPEN < found
    assert not any("chat" in path for _, path in found)  # Patients only use voice now.
    return sorted(found - OPEN)


@pytest.mark.anyio
@pytest.mark.parametrize(("method", "path"), protected_endpoints())
async def test_everything_else_needs_a_login(method: str, path: str) -> None:
    app.dependency_overrides[get_session] = app.dependency_overrides[get_read_session] = lambda: (
        None
    )
    path = path.replace("{doctor_id}", "1").replace("{appointment_id}", "0" * 32)
    async with make_client() as client:
        response = await client.request(method, path, json={} if method == "post" else None)
    app.dependency_overrides.clear()

    assert (response.status_code, response.json()["error"]) == (401, "not_logged_in")


@pytest.mark.anyio
async def test_invalid_request_does_not_repeat_the_password() -> None:
    async with make_client() as client:
        response = await client.post("/auth/login", json={"password": "hidden-value"})

    assert response.status_code == 422
    assert response.json()["fields"] == ["department_id", "email", "hospital_id"]
    assert "hidden-value" not in response.text


def test_login_limits() -> None:
    now = [0.0]
    limiter = LoginLimiter(clock=lambda: now[0])
    for _ in range(ATTEMPTS_PER_EMAIL):
        limiter.count("a")
    with pytest.raises(TooManyLogins):
        limiter.count("a")
    limiter.count("b")
    now[0] = EMAIL_WINDOW + 1
    limiter.count("a")
    limiter.succeeded("a")
    for number in range(ATTEMPTS_IN_TOTAL - 1):
        limiter.count(f"user-{number}")
    with pytest.raises(TooManyLogins):
        limiter.count("someone-else")


@pytest.mark.parametrize("password", ["8-chars!", "x" * 129, "aaaaaaaaaaaaaa", "a@clinic.test-123"])
def test_weak_passwords_are_refused(password: str) -> None:
    with pytest.raises(PasswordNotAllowed) as problem:
        check_password_rules(password, "a@clinic.test")
    assert password not in str(problem.value)


def test_nine_characters_are_enough() -> None:
    check_password_rules("9-chars-x", "a@clinic.test")


@pytest.mark.parametrize(
    "command",
    [
        ["app.staff.users", "create"],
        ["app.staff.users", "assign"],
        ["app.staff.users", "reset-password"],
        ["app.patients.reset_pin"],
    ],
)
def test_commands_need_a_terminal(command: list[str]) -> None:
    result = subprocess.run(
        [sys.executable, "-m", *command],
        input="a@clinic.test\nsome-password-1\nsome-password-1\n",
        capture_output=True,
        text=True,
    )

    assert result.returncode == 1
    assert "terminal" in result.stderr
    assert "some-password-1" not in result.stdout + result.stderr


def test_commands_have_no_password_option() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "app.staff.users", "create", "--password", "x"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2
