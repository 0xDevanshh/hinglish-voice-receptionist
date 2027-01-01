"""Collects a phone number that is spoken in parts, such as "98765", a pause, "43210".

Only code is involved here, so digits cannot be lost or made up by the model.
"""

import re
from dataclasses import dataclass
from enum import StrEnum

from app.agent.numbers import write_spoken_digits
from app.agent.safety import sounds_like_emergency
from app.booking.errors import InvalidPhoneNumber
from app.booking.validation import normalize_phone

# No \b next to Devanagari: Python does not count its vowel signs as letters.
_ASKS_FOR_PHONE = re.compile(r"phone|mobile|number|नंबर|नम्बर|फ़ोन|फोन|मोबाइल", re.IGNORECASE)
_ENDING = re.compile(
    r"[\s,.।]*(है|हैं|\bhai|\bis|और|\baur|\band|जी|\bji|\bdouble|\btriple|डबल|ट्रिपल)[\s,.।?!]*$",
    re.IGNORECASE,
)
# "दो" is also "please do", as in "बता दो". After another word it is not the digit 2.
_PLEASE_DO = re.compile(r"(?<=[^\s\d,.।\-])\s+(दो|do)[\s,.।?!]*$", re.IGNORECASE)
_REPEAT = re.compile(r"(\bdouble|\btriple|डबल|ट्रिपल)[\s,.।]*$", re.IGNORECASE)
_LAST_DIGITS = re.compile(r"\d[\d\s,.।\-–]*$")
# After one of these, the earlier digits no longer count.
_CORRECTION = re.compile(
    r"नहीं|नही|ग़?लत|सॉरी|फिर से|दोबारा|दुबारा|शुरू"
    r"|\b(nahi|nahin|no|galat|wrong|sorry|phir se|fir se|dobara|again|shuru|start over|actually)\b",
    re.IGNORECASE,
)
_START_AGAIN = re.compile(
    r"ग़?लत|फिर से|दोबारा|दुबारा|शुरू|^(नहीं[\s,.।]*)+$"
    r"|\b(galat|wrong|phir se|fir se|dobara|again|shuru|start over)\b|^((no|nahi)[\s,.।]*)+$",
    re.IGNORECASE,
)
PHONE_DIGITS = 10


class Problem(StrEnum):
    INCOMPLETE = "incomplete"
    TOO_LONG = "too_long"
    START_AGAIN = "start_again"


@dataclass(frozen=True)
class Heard:
    """What to do with the patient's words."""

    text: str  # Everything to answer, or to keep while the number is not complete
    problem: Problem | None = None  # Set when we must ask about the number ourselves
    digits: str = ""


def asks_for_phone(text: str) -> bool:
    return _ASKS_FOR_PHONE.search(text) is not None


def last_digits(text: str, *, collecting: bool) -> str:
    """The digits at the end, as in "mera number 987 65 hai". Empty if it ends in other words."""
    return _split(text, collecting=collecting)[1]


class PhoneNumberCollector:
    def __init__(self) -> None:
        self.kept = ""  # Words with an incomplete number, which the patient may continue

    def needs_more_time(self, text: str, *, asked: bool) -> bool:
        """True while the patient is probably still in the middle of a number."""
        digits = self._read(text, asked=asked).digits
        return bool(digits) and not _is_complete(digits) and len(digits) < PHONE_DIGITS

    def take(self, text: str, *, asked: bool) -> Heard:
        """Use the patient's words. An incomplete number is kept for the next part."""
        heard = self._read(text, asked=asked)
        self.kept = heard.text if heard.problem else self.kept if asked and not heard.digits else ""
        return heard

    def _read(self, text: str, *, asked: bool) -> Heard:
        if sounds_like_emergency(text):
            return Heard(text)
        kept = self.kept if asked else ""
        repeat = _REPEAT.search(kept)
        if repeat and _split(f"{repeat[1]} {text}", collecting=True)[1]:
            text = f"{repeat[1]} {text}"  # "double", a pause, "eight"
        collecting = asked or asks_for_phone(text)
        before, digits = _split(text, collecting=collecting)
        words, kept_digits = _split(kept, collecting=True)

        corrections = list(_CORRECTION.finditer(text)) if collecting else []
        if corrections and (kept_digits or _digits_before(text, corrections[-1].start())):
            after = _split(text[corrections[-1].end() :], collecting=True)[1]
            if after:
                before, digits, kept_digits = words or _first_words(text), after, ""
            elif _START_AGAIN.search(text) and not _is_complete(digits):
                return Heard(words, Problem.START_AGAIN)

        if not digits:
            return Heard(text)
        if kept_digits and not _is_complete(digits) and len(digits) < PHONE_DIGITS:
            before, digits = f"{words} {before}", kept_digits + digits
        elif words and words not in before:
            before = f"{words} {before}"

        whole = f"{before.strip()} {digits}".strip()
        if _is_complete(digits) or len(digits) == PHONE_DIGITS:
            return Heard(whole, digits=digits)
        # A short number may be something else, such as a year or an age.
        if not collecting and len(digits) < 5:
            return Heard(text, digits=digits if len(digits) >= 3 else "")
        if len(digits) > PHONE_DIGITS and not _may_continue(digits):
            return Heard(before.strip(), Problem.TOO_LONG, digits)
        repeat = _REPEAT.search(text)
        return Heard(f"{whole} {repeat[1]}" if repeat else whole, Problem.INCOMPLETE, digits)


def missing_digits(digits: str) -> int:
    return (_full_length(digits) if len(digits) > PHONE_DIGITS else PHONE_DIGITS) - len(digits)


def _split(text: str, *, collecting: bool) -> tuple[str, str]:
    """Split into the words before the last number, and that number's digits."""
    please = _PLEASE_DO.search(text)
    if please and not _digits_before(text.split()[-2], len(text)):
        return text, ""
    text = write_spoken_digits(text, min_digits=1 if collecting else 4)
    while (shorter := _ENDING.sub("", text)) != text:
        text = shorter
    match = _LAST_DIGITS.search(text)
    if not match:
        return text, ""
    digits = "".join(str(int(char)) for char in match.group() if char.isdecimal())
    return text[: match.start()].strip(), digits


def _digits_before(text: str, position: int) -> bool:
    return any(char.isdecimal() for char in write_spoken_digits(text[:position], min_digits=1))


def _first_words(text: str) -> str:
    """The words before the first digit, such as "mera number"."""
    return re.split(r"\d", write_spoken_digits(text, min_digits=1), maxsplit=1)[0].strip()


def _is_complete(digits: str) -> bool:
    try:
        normalize_phone(digits)
    except InvalidPhoneNumber:
        return False
    return True


def _full_length(digits: str) -> int:
    return {"0": 11, "9": 12}.get(digits[0], PHONE_DIGITS)


def _may_continue(digits: str) -> bool:
    """A number can also start with 0 or 91, and is then longer than 10 digits."""
    return digits[:1] == "0" and len(digits) < 11 or digits[:2] == "91" and len(digits) < 12
