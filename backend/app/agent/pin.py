"""The step where a patient gives their 4-digit PIN. Only code is involved, never the model.

The model starts it by calling a tool, and is told only whether it worked. Wherever a PIN could
appear in the patient's words, `hide_pin` puts a placeholder in its place first.
"""

import asyncio
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from enum import StrEnum

from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.conversation import Conversation, Patient, PinStep, Reply
from app.agent.language import agrees, declines, say
from app.agent.numbers import (
    CORRECTION,
    PLEASE_DO,
    REPEAT,
    START_AGAIN,
    has_digits,
    write_spoken_digits,
)
from app.patients import pins
from app.patients.pins import PIN_DIGITS, NewPin
from app.staff.errors import PatientLoginFailed, StaffError, TooManyLogins

logger = logging.getLogger(__name__)

PLACEHOLDER = "[PIN]"
CHECK_TIMEOUT_SECONDS = 10
PHONE_DIGITS = 10

_PIN = re.compile(r"\bpin\b|पिन", re.IGNORECASE)
_PHONE = re.compile(r"phone|mobile|number|नंबर|नम्बर|फ़ोन|फोन|मोबाइल", re.IGNORECASE)
# A clock time or a date is not part of a PIN. Anything else made of digits could be.
_NUMBERS = re.compile(
    r"(?P<time>\d{1,2}:\d{2}|\d{1,2}\s*(?:baje|बजे|am\b|pm\b|o'?clock|tari[kq]?h|तारीख|तारीख़"
    r"|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b))"
    r"|(?P<digits>\d(?:[\s,.।\-–]*\d)*)",
    re.IGNORECASE,
)
# Words that people say around a PIN.
_FILLERS = set(
    """pin पिन mera मेरा my is it's its the code hai है ji जी haan हाँ हां yes ok aur और and phir फिर
    last aakhri number नंबर to तो ka का double triple डबल ट्रिपल""".split()
)


class Said(StrEnum):
    COMPLETE = "complete"
    INCOMPLETE = "incomplete"
    TOO_LONG = "too_long"
    START_AGAIN = "start_again"
    YES = "yes"
    OTHER = "other"  # Not about the PIN, so the model answers


@dataclass(frozen=True)
class Found:
    digits: str = field(repr=False)
    hidden: str  # The same words without the digits


def hide_pin(text: str, *, expecting: bool) -> str:
    """Replace everything that could be a PIN. Phone numbers, times and dates stay."""
    return _find(text, expecting=expecting).hidden


def is_about_phone(text: str) -> bool:
    """True if the patient goes back to their phone number while we wait for the PIN."""
    if _has_phone_number(text):
        return True
    digits = len(_find(text, expecting=True).digits)
    return bool(_PHONE.search(text)) and not _PIN.search(text) and (not digits or digits > 4)


def needs_more_time(step: PinStep, text: str) -> bool:
    """True while the patient is probably still in the middle of the PIN."""
    return bool(text) and read_pin(replace(step), text) is Said.INCOMPLETE


def read_pin(step: PinStep, text: str) -> Said:
    """Add the patient's words to the step. Digits from before a pause are kept."""
    corrections = list(CORRECTION.finditer(text))
    if corrections:
        after = text[corrections[-1].end() :]
        if _find(after, expecting=True).digits:
            text, step.kept, step.checking = after, "", False
        elif (step.kept or _find(text, expecting=True).digits) and (
            step.checking or START_AGAIN.search(text)
        ):
            step.kept, step.checking = "", False
            return Said.START_AGAIN

    digits = _find(text, expecting=True).digits
    repeat = REPEAT.search(text)
    if not digits and not repeat:
        if step.checking and declines(text):
            step.kept, step.checking = "", False
            return Said.START_AGAIN
        return Said.YES if step.checking and agrees(text) else Said.OTHER
    if step.checking:  # Other digits after we showed a whole PIN: they replace it
        step.kept, step.checking = "", False
    if len(digits) < PIN_DIGITS:
        digits = _find(f"{step.kept} {text}", expecting=True).digits
    if len(digits) > PIN_DIGITS:
        step.kept = ""
        return Said.TOO_LONG
    step.kept = f"{digits} {repeat[1]}" if repeat and len(digits) < PIN_DIGITS else digits
    return Said.COMPLETE if len(digits) == PIN_DIGITS else Said.INCOMPLETE


class PinDesk:
    """Collects and checks the PIN, and then marks the conversation as verified."""

    def __init__(self, open_session: Callable[[], AsyncSession]) -> None:
        self._open_session = open_session

    async def take(
        self, conversation: Conversation, step: PinStep, text: str, typed: str | None
    ) -> Reply | None:
        """Return what to say, or None if the PIN is right or the words were not about it.

        After None, `conversation.pin_step` is empty only if the PIN was accepted.
        """
        if typed is not None:
            step.kept, step.checking = typed, False
            said = Said.YES if pins.is_pin(typed) else Said.TOO_LONG
        else:
            said = read_pin(step, text)
        digits = step.digits
        if said is Said.OTHER:
            return None
        if said in (Said.COMPLETE, Said.YES) and pins.is_weak(digits):
            step.kept, step.checking = "", False
            return self._say(conversation, "pin_weak")
        if said is Said.COMPLETE and conversation.spoken:
            # We may have misheard it, so the patient looks at the screen before it is used.
            step.checking = True
            return self._say(conversation, "pin_check")
        if said in (Said.COMPLETE, Said.YES):
            step.kept, step.checking = "", False
            return await self._check(conversation, step, digits)
        return self._say(
            conversation,
            f"pin_{said}",
            count=str(len(digits)),
            missing=str(PIN_DIGITS - len(digits)),
        )

    async def _check(self, conversation: Conversation, step: PinStep, pin: str) -> Reply | None:
        try:
            async with asyncio.timeout(CHECK_TIMEOUT_SECONDS), self._open_session() as session:
                found = await pins.check_pin(
                    session,
                    step.phone,
                    pin,
                    ip=conversation.caller_ip,
                    # Only someone who is booking can be a new patient.
                    allow_new=step.booking is not None,
                )
        except PatientLoginFailed:
            logger.info("pin outcome=wrong")
            return self._say(conversation, "pin_wrong")
        except TooManyLogins:
            logger.info("pin outcome=locked")
            conversation.pin_step = None
            return self._say(conversation, "pin_locked")
        except (StaffError, *_database_errors()) as error:
            logger.warning("pin outcome=error type=%s", type(error).__name__)
            return self._say(conversation, "pin_problem")
        logger.info("pin outcome=%s", "new" if isinstance(found, NewPin) else "ok")
        conversation.pin_step = None
        conversation.patient = (
            Patient(step.phone, new_pin_hash=found.pin_hash)
            if isinstance(found, NewPin)
            else Patient(step.phone, id=found.id)
        )
        return None

    @staticmethod
    def _say(conversation: Conversation, sentence: str, **values: str) -> Reply:
        return Reply(say(sentence, conversation.language, **values))


def _database_errors() -> tuple[type[Exception], ...]:
    from app.agent.tools import DATABASE_ERRORS  # Imported here because tools use this file

    return DATABASE_ERRORS


def _find(text: str, *, expecting: bool) -> Found:
    """Find the digits that could be a PIN. Unless we expect one, only 4 together count."""
    any_length = expecting or _PIN.search(text) is not None
    head, tail = text, ""
    please = PLEASE_DO.search(text)
    if please and not has_digits(text[: please.start()].split()[-1]):
        head, tail = text[: please.start()], text[please.start() :]  # "bata do" is not a 2
    fewest = PIN_DIGITS
    if any_length:
        # Next to other words, one or two digit words are probably not digits, as in "ek minute".
        rest = re.sub(r"\d", " ", write_spoken_digits(head, min_digits=1)).casefold()
        words = re.split(r"[\s,.।?!\-–]+", rest)
        fewest = 3 if any(word and word not in _FILLERS for word in words) else 1
    written = write_spoken_digits(head, min_digits=fewest)
    digits = ""

    def hide(match: re.Match[str]) -> str:
        nonlocal digits
        group = "".join(str(int(char)) for char in match[0] if char.isdecimal())
        if match["time"] or len(group) >= PHONE_DIGITS:
            return match[0]
        if not any_length and len(group) != PIN_DIGITS:
            return match[0]
        digits += group
        return PLACEHOLDER

    hidden = _NUMBERS.sub(hide, written)
    if not digits:
        return Found("", text)
    return Found(digits, hidden + tail)


def _has_phone_number(text: str) -> bool:
    written = write_spoken_digits(text, min_digits=1)
    return any(
        sum(char.isdecimal() for char in match[0]) >= PHONE_DIGITS
        for match in _NUMBERS.finditer(written)
    )
