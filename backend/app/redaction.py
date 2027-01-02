"""Hides connection details and keys in everything this project prints or logs.

Call `install()` once at the start of a program. In a shell, pipe any output through
`python -m app.redaction`.
"""

import logging
import re
import sys
import traceback
from collections.abc import Iterable
from functools import cache
from types import TracebackType
from typing import Any, TextIO
from urllib.parse import unquote, urlsplit

HIDDEN = "<hidden>"

_PATTERNS = [
    re.compile(r"\bpostgres(?:ql)?(?:\+\w+)?://[^\s'\"<>]+", re.IGNORECASE),
    re.compile(r"\b[\w.-]+\.neon\.(?:tech|build)\b", re.IGNORECASE),
    re.compile(r"\bep-[a-z]+-[a-z]+-[a-z0-9]+(?:-pooler)?\b"),
]
# As in "host=... user=...", "'password': '...'", 'user "..."' and "api-subscription-key: ..."
_NAMED = re.compile(
    r"(?P<name>\b(?:host|hostaddr|user|username|password|passwd|api[-_ ]?(?:subscription[-_])?key"
    r"|authorization)\b['\"]?\s*(?:[=:]\s*|(?=['\"])))"
    r"(?P<value>'[^'\n]+'|\"[^\"\n]+\"|(?:Bearer\s+)?[^\s,;)'\"]+)",
    re.IGNORECASE,
)


@cache
def _secrets() -> tuple[str, ...]:
    """The real values from our settings, longest first."""
    from app.config import get_settings

    try:
        settings = get_settings()
    except Exception:  # Broken settings must not stop an error from being shown.
        return ()
    values: set[str] = set()
    for name in ("database_url", "test_database_url", "sarvam_api_key", "pin_secret"):
        value = getattr(settings, name, None)
        value = value.get_secret_value() if hasattr(value, "get_secret_value") else value
        if not value:
            continue
        values.add(value)
        if "://" in value:
            values |= _url_parts(value)
    return tuple(sorted(values, key=len, reverse=True))


def _url_parts(url: str) -> set[str]:
    parts = urlsplit(url)
    host = parts.hostname or ""
    found = {host, host.replace("-pooler", ""), parts.username, parts.password}
    found |= {unquote(part) for part in (parts.username, parts.password) if part}
    # Very short or everyday values would hide ordinary words.
    return {part for part in found if part and len(part) >= 6 and part not in {"localhost"}}


def redact(text: str, secrets: Iterable[str] | None = None) -> str:
    for secret in _secrets() if secrets is None else secrets:
        text = text.replace(secret, HIDDEN)
    for pattern in _PATTERNS:
        text = pattern.sub(HIDDEN, text)
    return _NAMED.sub(lambda match: f"{match['name']}{HIDDEN}", text)


class RedactingFormatter(logging.Formatter):
    """Formats as before, including tracebacks, and then hides the details."""

    def __init__(self, original: logging.Formatter) -> None:
        super().__init__()
        self._original = original

    def format(self, record: logging.LogRecord) -> str:
        return redact(self._original.format(record))


class RedactingStream:
    """Hides details in everything that is printed, one whole line at a time."""

    def __init__(self, stream: TextIO) -> None:
        self._stream = stream
        self._line = ""

    def write(self, text: str) -> int:
        *lines, self._line = (self._line + text).split("\n")
        for line in lines:
            self._stream.write(redact(line) + "\n")
        return len(text)

    def flush(self) -> None:
        if self._line:
            self._stream.write(redact(self._line))
            self._line = ""
        self._stream.flush()

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)


def install(*, output: bool = False) -> None:
    """Hide details in logs and crashes. With output=True, also in everything printed."""
    if output and not isinstance(sys.stdout, RedactingStream):
        sys.stdout = RedactingStream(sys.stdout)
        sys.stderr = RedactingStream(sys.stderr)
    loggers = [logging.getLogger(), *map(logging.getLogger, list(logging.root.manager.loggerDict))]
    for handler in {handler for logger in loggers for handler in logger.handlers}:
        if not isinstance(handler.formatter, RedactingFormatter):
            handler.setFormatter(RedactingFormatter(handler.formatter or logging.Formatter()))
    if logging.lastResort and not isinstance(logging.lastResort.formatter, RedactingFormatter):
        logging.lastResort.setFormatter(RedactingFormatter(logging.Formatter()))
    sys.excepthook = _print_crash


def _print_crash(
    kind: type[BaseException], error: BaseException, trace: TracebackType | None
) -> None:
    sys.stderr.write(redact("".join(traceback.format_exception(kind, error, trace))))
    sys.stderr.flush()


if __name__ == "__main__":
    for line in sys.stdin:
        sys.stdout.write(redact(line))
        sys.stdout.flush()
