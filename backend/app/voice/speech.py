"""What the voice says. The screen keeps the normal written form.

For example, "98765 43210" on the screen is spoken as "nine eight seven, six five four, ...".
"""

import re

from app.agent.language import Language, plain_doctor_name

_FIXED = {
    "greeting": {
        Language.ENGLISH: "Hello! I am the clinic's AI assistant. How can I help you "
        "with an appointment?",
        Language.HINDI: "नमस्ते! मैं clinic की AI assistant हूँ। Appointment के लिए मैं आपकी क्या मदद करूँ?",
    },
    "filler": {
        Language.ENGLISH: "One second, let me check.",
        Language.HINDI: "एक second, मैं check करती हूँ।",
    },
    "number_incomplete": {
        Language.ENGLISH: "I heard {count} digits of your phone number: {digits}. Please tell me "
        "the other {missing} digits.",
        Language.HINDI: "मैंने आपके phone number के {count} digits सुने: {digits}। बाकी {missing} digits "
        "बताइए।",
    },
    "number_too_long": {
        Language.ENGLISH: "I heard {count} digits, but a phone number has 10. Please say the "
        "whole number again.",
        Language.HINDI: "मैंने {count} digits सुने, लेकिन phone number में 10 digits होते हैं। "
        "कृपया पूरा number फिर से बताइए।",
    },
    "number_start_again": {
        Language.ENGLISH: "No problem. Please say the whole phone number from the start.",
        Language.HINDI: "कोई बात नहीं। कृपया पूरा phone number शुरू से बताइए।",
    },
    "are_you_there": {
        Language.ENGLISH: "Hello, are you still there? If not, I will end this call.",
        Language.HINDI: "Hello, क्या आप line पर हैं? जवाब नहीं मिला तो मैं call बंद कर दूँगी।",
    },
    "goodbye_silence": {
        Language.ENGLISH: "I will end the call now. Thank you.",
        Language.HINDI: "मैं अब call बंद कर रही हूँ। धन्यवाद।",
    },
    "goodbye_time_limit": {
        Language.ENGLISH: "This call has reached its time limit. Please call again. Thank you.",
        Language.HINDI: "Call का समय पूरा हो गया है। कृपया दोबारा call कीजिए। धन्यवाद।",
    },
}

_DIGITS = "zero one two three four five six seven eight nine".split()
_HOURS = "बारह एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह".split()  # Index 0 is 12 o'clock
_PHONE = re.compile(r"(?:\+91[\s-]?)?(?<!\d)([6-9]\d{2})(\d{2})[\s-]?(\d)(\d{4})(?!\d)")
_TIME = re.compile(r"(?<![\d:])(\d{1,2}):(\d{2})(?![\d:])(\s*(?:AM|PM))?(\s*बजे)?", re.IGNORECASE)
_MONTHS = (
    "January|February|March|April|May|June|July|August|September|October|November|December|"
    "जनवरी|फ़रवरी|फरवरी|मार्च|अप्रैल|मई|जून|जुलाई|अगस्त|सितंबर|अक्टूबर|नवंबर|दिसंबर"
)


def fixed(sentence: str, language: Language, **values: object) -> str:
    known = Language.ENGLISH if language == Language.ENGLISH else Language.HINDI
    return _FIXED[sentence][known].format(**values)


def for_speech(text: str, language: Language) -> str:
    """Rewrite numbers, times, dates and doctors' names so that they sound natural."""
    english = language == Language.ENGLISH
    text = plain_doctor_name(text)
    text = re.sub(r"\bDr\b\.?|डॉ\.", "Doctor" if english else "डॉक्टर", text)
    text = _PHONE.sub(_say_phone, text)
    text = re.sub(r"(?<!\d)112(?!\d)", "one one two", text)
    # Part of a number, which is shown as "9 8 7 6 5"
    text = re.sub(r"(?<!\d)\d(?: \d)+(?!\d)", lambda match: _say_digits(match[0]), text)
    text = re.sub(rf"({_MONTHS}),? 20\d\d\b", r"\1", text)
    text = _TIME.sub(_say_time_in_english if english else _say_time_in_hindi, text)
    if not english:
        text = re.sub(
            r"(?<![\d:])(\d{1,2})(?=\s*बजे)", lambda match: _HOURS[int(match[1]) % 12], text
        )
    return text


def part_heard(text: str, speech: str, seconds: float) -> str:
    """About how much of the text was spoken in this time, in whole words.

    Sarvam does not send word timings, so this is a careful guess that errs on the short side.
    """
    share = min(seconds / (len(speech) / SPEECH_CHARACTERS_PER_SECOND), 0.9) if speech else 0
    words = text.split()
    heard = words[: int(len(words) * share)]
    return f"{' '.join(heard)} …" if heard else ""


SPEECH_CHARACTERS_PER_SECOND = 12


def _say_digits(digits: str) -> str:
    return " ".join(_DIGITS[int(digit)] for digit in digits.split())


def _say_phone(match: re.Match[str]) -> str:
    first, second, third, last = match.groups()
    groups = (first, second + third, last)
    return ", ".join(" ".join(_DIGITS[int(digit)] for digit in group) for group in groups)


def _say_time_in_english(match: re.Match[str]) -> str:
    hour, minute, suffix = int(match[1]), match[2], (match[3] or "").strip().upper()
    if hour > 12:
        hour, suffix = hour - 12, suffix or "PM"
    clock = f"{hour}" if minute == "00" else f"{hour}:{minute}"
    if minute == "00" and not suffix:
        suffix = "o'clock"
    return f"{clock} {suffix}".strip()


def _say_time_in_hindi(match: re.Match[str]) -> str:
    hour, minute = int(match[1]) % 12, int(match[2])
    word, next_word = _HOURS[hour], _HOURS[(hour + 1) % 12]
    if minute == 30:
        half = {1: "डेढ़", 2: "ढाई"}.get(hour, f"साढ़े {word}")
        return f"{half} बजे"
    if minute == 15:
        return f"सवा {word} बजे"
    if minute == 45:
        return f"पौने {next_word} बजे"
    return f"{word} बजकर {minute} मिनट" if minute else f"{word} बजे"
