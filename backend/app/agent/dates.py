"""Finds the dates a sentence names, such as "kal", "Sunday" or "13 January".

Used to notice when an action is for a different date from the one the patient asked for.
Words it does not know only mean that this extra check is skipped or asks one more question.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta

# No \b next to Devanagari: Python does not count its vowel signs as letters.
_WEEKDAYS = [
    r"\bmonday\b|\bsom(?:vaa?r|waa?r)\b|सोमवार|मंडे|मन्डे",
    r"\btuesday\b|\bmangal(?:vaa?r|waa?r)?\b|मंगल(?:वार)?|ट्यूज़?डे|ट्यूसडे",
    r"\bwednesday\b|\bbudh(?:vaa?r|waa?r)?\b|बुध(?:वार)?|वेडनेस ?डे|वेडनसडे|वेन्सडे",
    r"\bthursday\b|\bguru(?:vaa?r|waa?r)\b|\bb[rv]ihaspati(?:vaa?r|waa?r)?\b|गुरुवार|गुरूवार|बृहस्पतिवार|थर्सडे",
    r"\bfriday\b|\bshukra?(?:vaa?r|waa?r)\b|शुक्रवार|फ्राइडे|फ़्राइडे",
    r"\bsaturday\b|\bshani(?:vaa?r|waa?r)\b|शनिवार|सैटरडे|सैटर्डे|सेटरडे",
    r"\bsunday\b|\b(?:ravi|it|eet)(?:vaa?r|waa?r)\b|रविवार|इतवार|संडे|सन्डे",
]
_MONTHS = [
    r"jan(?:uary)?|जनवरी", r"feb(?:ruary)?|फ़?रवरी|फरवरी", r"mar(?:ch)?|मार्च",
    r"apr(?:il)?|अप्रैल", r"may|मई", r"june?|जून", r"july?|जुलाई", r"aug(?:ust)?|अगस्त",
    r"sept?(?:ember)?|सितंबर|सितम्बर", r"oct(?:ober)?|अक्टूबर|अक्तूबर",
    r"nov(?:ember)?|नवंबर|नवम्बर", r"dec(?:ember)?|दिसंबर|दिसम्बर",
]  # fmt: skip
_ANY_WEEKDAY = "|".join(_WEEKDAYS)
_ANY_MONTH = "|".join(_MONTHS)
_DAY = r"(?P<day_first>(?<![\d:])\d{1,2})"

# An optional weekday belongs to the date, as in "Sunday, 13 January".
_FULL_DATE = re.compile(
    rf"(?:(?:{_ANY_WEEKDAY})[\s,]*)?(?:"
    rf"(?P<iso>\d{{4}}-\d{{2}}-\d{{2}})"
    rf"|{_DAY}(?:st|nd|rd|th)?\s*(?:of\s+)?(?P<month>{_ANY_MONTH})(?![a-z])"
    rf"|\b(?P<month_first>{_ANY_MONTH})\s+(?P<day_last>\d{{1,2}})(?:st|nd|rd|th)?(?![\d:])"
    rf"|(?P<day_only>(?<![\d:])\d{{1,2}})(?:(?:st|nd|rd|th)\b|\s*(?:tarikh|tareekh|taarikh|तारीख|तारीख़))"
    r")",
    re.IGNORECASE,
)
_RELATIVE = [
    (2, re.compile(r"\bday after tomorrow\b|\bpars?on?\b|परसों|परसो", re.IGNORECASE)),
    (
        1,
        re.compile(
            r"\btomorrow\b|\bkal\b|(?<![\u0900-\u097F])कल(?![\u0900-\u097F])|टुमारो", re.IGNORECASE
        ),
    ),
    (0, re.compile(r"\btoday\b|\baaj\b(?! ?kal\b)|आज(?! ?कल)|टुडे", re.IGNORECASE)),
]
_NEXT = re.compile(r"(\bnext|\bagl[ei]|अगले|अगली)\s*$", re.IGNORECASE)
# "kal se bukhar hai" is about the past, and "Tuesday wali appointment" already exists.
_NOT_A_WISH_AFTER = re.compile(
    r"\s*(ko\s+|को\s*)?(se\b|से(?![\u0900-\u097F])|wali\b|waali\b|वाली)", re.IGNORECASE
)
_NOT_A_WISH_BEFORE = re.compile(r"\bsince\s*$", re.IGNORECASE)
_NO_AFTER = re.compile(r"\s*(ko\s+|को\s*)?(nahi|nahin|नहीं|नही)", re.IGNORECASE)
_NO_BEFORE = re.compile(r"\bnot\s+(on\s+)?$", re.IGNORECASE)


@dataclass(frozen=True)
class NamedDates:
    wanted: frozenset[date]
    refused: frozenset[date]  # As in "Sunday nahi"


def find_dates(text: str, today: date) -> NamedDates:
    """Dates without a year mean the next one, because appointments are in the future."""
    wanted: set[date] = set()
    refused: set[date] = set()
    for start, end, dates in _find_all(text, today):
        before, after = text[:start], text[end:]
        if _NOT_A_WISH_AFTER.match(after) or _NOT_A_WISH_BEFORE.search(before):
            continue
        no = _NO_AFTER.match(after) or _NO_BEFORE.search(before)
        (refused if no else wanted).update(dates)
    return NamedDates(frozenset(wanted), frozenset(refused - wanted))


def mentioned_dates(text: str, today: date) -> set[date]:
    """Every date in the text, for example in something we said."""
    return {day for _, _, dates in _find_all(text, today) for day in dates}


def _find_all(text: str, today: date) -> Iterator[tuple[int, int, set[date]]]:
    for match in _FULL_DATE.finditer(text):
        if day := _read_full_date(match, today):
            yield match.start(), match.end(), {day}
            text = _blank(text, match)
    for offset, pattern in _RELATIVE:
        for match in pattern.finditer(text):
            yield match.start(), match.end(), {today + timedelta(days=offset)}
            text = _blank(text, match)
    for weekday, names in enumerate(_WEEKDAYS):
        for match in re.finditer(names, text, re.IGNORECASE):
            first = today + timedelta(days=(weekday - today.weekday()) % 7)
            # "Next Sunday" can mean either of two Sundays. So can "Monday" on a Monday.
            both = first == today or _NEXT.search(text[: match.start()])
            dates = {first, first + timedelta(days=7)} if both else {first}
            yield match.start(), match.end(), dates


def _blank(text: str, match: re.Match[str]) -> str:
    return text[: match.start()] + " " * len(match.group()) + text[match.end() :]


def _read_full_date(match: re.Match[str], today: date) -> date | None:
    try:
        if match["iso"]:
            return date.fromisoformat(match["iso"])
        if match["day_only"]:
            return _next_day(int(match["day_only"]), None, today)
        name = match["month"] or match["month_first"]
        month = next(
            number
            for number, pattern in enumerate(_MONTHS, start=1)
            if re.fullmatch(pattern, name, re.IGNORECASE)
        )
        return _next_day(int(match["day_last"] or match["day_first"]), month, today)
    except ValueError:
        return None


def _next_day(day: int, month: int | None, today: date) -> date | None:
    """The next date with this day, and this month if it is known."""
    for offset in range(366):
        candidate = today + timedelta(days=offset)
        if candidate.day == day and month in (None, candidate.month):
            return candidate
    return None
