import io
import logging
import subprocess
import sys

import pytest

from app import redaction
from app.redaction import RedactingFormatter, RedactingStream, redact

# Made-up values
HOST = "ep-quiet-river-a1b2c3d4-pooler.ap-southeast-1.aws.neon.tech"
URL = f"postgresql://clinic_owner:s3cr3t-pass@{HOST}/clinicdb?sslmode=require"
SECRETS = ["ep-quiet-river", "clinic_owner", "s3cr3t-pass", "neon.tech"]


@pytest.mark.parametrize(
    "text",
    [
        URL,
        URL.replace("postgresql://", "postgresql+psycopg://"),
        f"connection to host={HOST} user=clinic_owner password=s3cr3t-pass failed",
        f"<Connection [BAD] (host={HOST} user=clinic_owner database=x) at 0x1>",
        f"{{'host': '{HOST}', 'user': 'clinic_owner', 'password': 's3cr3t-pass'}}",
        f"connection to server at \"{HOST}\" failed for user 'clinic_owner'",
    ],
)
def test_connection_details_are_hidden(text: str) -> None:
    safe = redact(text, secrets=())

    assert not any(secret in safe for secret in SECRETS)
    assert "<hidden>" in safe


def test_real_values_are_hidden_anywhere(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(redaction, "_secrets", lambda: tuple(redaction._url_parts(URL)))

    assert redact("hello clinic_owner, s3cr3t-pass!") == "hello <hidden>, <hidden>!"


def test_normal_logs_do_not_change() -> None:
    line = "INFO: tool=prepare_booking outcome=ok ms=12 pool_wait_ms=0 connects=1 queries=2"

    assert redact(line, secrets=()) == line


def test_logs_and_tracebacks_are_hidden() -> None:
    output = io.StringIO()
    handler = logging.StreamHandler(output)
    handler.setFormatter(RedactingFormatter(logging.Formatter()))
    logger = logging.Logger("test")
    logger.addHandler(handler)
    try:
        raise OSError(URL)
    except OSError:
        logger.exception("cannot reach %s", HOST)

    assert "Traceback" in output.getvalue()
    assert not any(secret in output.getvalue() for secret in SECRETS)


def test_printed_text_is_hidden_even_in_pieces() -> None:
    output = io.StringIO()
    stream = RedactingStream(output)
    stream.write("url " + URL[:40])
    stream.write(URL[40:] + "\ndone")
    stream.flush()

    assert output.getvalue() == "url <hidden>\ndone"


def test_crashing_program_hides_details() -> None:
    code = f"from app.redaction import install; install(); raise OSError({URL!r})"
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)

    assert "OSError: <hidden>" in result.stderr
    assert not any(secret in result.stderr for secret in SECRETS)


def test_shell_filter() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "app.redaction"], input=URL, capture_output=True, text=True
    )

    assert result.stdout == "<hidden>"
