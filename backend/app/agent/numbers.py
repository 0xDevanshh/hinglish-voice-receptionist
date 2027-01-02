"""Turn spoken digits into numbers, such as "double nine eight" into "998".

Speech recognition usually writes digits, but not always. Only long runs are changed, so
"do baje" (two o'clock) and "ek appointment" stay as words.
"""

import re

MIN_DIGITS = 4

_WORDS = {
    "0": "zero oh shunya sifar शून्य ज़ीरो जीरो ज़ीरो सिफर ओ",
    "1": "one ek एक वन",
    "2": "two do दो टू",
    "3": "three teen तीन थ्री",
    "4": "four char chaar चार फोर फ़ोर फ़ोर",
    "5": "five paanch panch पाँच पांच फाइव फ़ाइव फ़ाइव",
    "6": "six chhe chhah che cheh छह छः छे छ सिक्स",
    "7": "seven saat सात सेवन सेवेन",
    "8": "eight aath आठ एट",
    "9": "nine nau नौ नाइन",
}
_DIGITS = {word: digit for digit, words in _WORDS.items() for word in words.split()}
_TENS = {
    word: digit
    for digit, word in enumerate(
        "twenty thirty forty fifty sixty seventy eighty ninety".split(), start=2
    )
}
_REPEATS = {"double": 2, "डबल": 2, "triple": 3, "ट्रिपल": 3, "tripple": 3}
_SEPARATORS = re.compile(r"[\s,.।\-–]*")
_TOKEN = re.compile(r"\d+|[^\s\d,.।\-–?!]+")


def write_spoken_digits(text: str, *, min_digits: int = MIN_DIGITS) -> str:
    """Replace each long run of spoken digits. Pass min_digits=1 inside a phone number."""
    result, position, run_start, digits, has_words = [], 0, None, "", False
    run_end, repeat, tens = 0, 1, None

    def finish_run() -> None:
        nonlocal position, run_start, digits, repeat, tens, has_words
        if run_start is not None and has_words and len(digits) >= min_digits:
            result.append(text[position:run_start] + digits)
            position = run_end
        run_start, digits, repeat, tens, has_words = None, "", 1, None, False

    for token in _TOKEN.finditer(text):
        word = token.group().casefold()
        joined = _SEPARATORS.fullmatch(text, run_end, token.start())
        if run_start is not None and not joined:
            finish_run()
        if word.isdecimal():
            value = "".join(str(int(char)) for char in word)
        elif word in _DIGITS:
            value, has_words = _DIGITS[word], True
        elif word in _TENS:
            value, has_words = f"{_TENS[word]}0", True
        elif word in _REPEATS:
            if run_start is None:
                run_start, run_end = token.start(), token.start()
            # Not part of the run until a digit follows.
            repeat, tens = _REPEATS[word], None
            run_end = token.end()
            continue
        else:
            finish_run()
            continue
        if run_start is None:
            run_start = token.start()
        if tens and len(value) == 1 and value != "0" and not word.isdecimal():
            digits = digits[:-1] + value  # "ninety eight" is 98
        elif repeat > 1:
            digits += value[0] * repeat + value[1:]
            has_words = True
        else:
            digits += value
        repeat, tens, run_end = 1, word in _TENS, token.end()
    finish_run()
    return "".join(result) + text[position:]


# Used for phone numbers and PINs, which patients often say in parts.
# No \b next to Devanagari: Python does not count its vowel signs as letters.
_ENDING = re.compile(
    r"[\s,.।]*(है|हैं|\bhai|\bis|और|\baur|\band|जी|\bji|\bdouble|\btriple|डबल|ट्रिपल)[\s,.।?!]*$",
    re.IGNORECASE,
)
# "दो" is also "please do", as in "बता दो". After another word it is not the digit 2.
PLEASE_DO = re.compile(r"(?<=[^\s\d,.।\-])\s+(दो|do)[\s,.।?!]*$", re.IGNORECASE)
REPEAT = re.compile(r"(\bdouble|\btriple|डबल|ट्रिपल)[\s,.।]*$", re.IGNORECASE)
_LAST_DIGITS = re.compile(r"\d[\d\s,.।\-–]*$")
# After one of these, the earlier digits no longer count.
CORRECTION = re.compile(
    r"नहीं|नही|ग़?लत|सॉरी|फिर से|दोबारा|दुबारा|शुरू"
    r"|\b(nahi|nahin|no|galat|wrong|sorry|phir se|fir se|dobara|again|shuru|start over|actually)\b",
    re.IGNORECASE,
)
START_AGAIN = re.compile(
    r"ग़?लत|फिर से|दोबारा|दुबारा|शुरू|^(नहीं[\s,.।]*)+$"
    r"|\b(galat|wrong|phir se|fir se|dobara|again|shuru|start over)\b|^((no|nahi)[\s,.।]*)+$",
    re.IGNORECASE,
)


def split_digits(text: str, *, collecting: bool) -> tuple[str, str]:
    """Split into the words before the last number, and that number's digits."""
    please = PLEASE_DO.search(text)
    if please and not has_digits(text.split()[-2]):
        return text, ""
    text = write_spoken_digits(text, min_digits=1 if collecting else 4)
    while (shorter := _ENDING.sub("", text)) != text:
        text = shorter
    match = _LAST_DIGITS.search(text)
    if not match:
        return text, ""
    digits = "".join(str(int(char)) for char in match.group() if char.isdecimal())
    return text[: match.start()].strip(), digits


def has_digits(text: str) -> bool:
    return any(char.isdecimal() for char in write_spoken_digits(text, min_digits=1))
