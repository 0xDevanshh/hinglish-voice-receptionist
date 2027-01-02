"""Matches what the patient said to the names of hospitals, departments and doctors.

Speech recognition may write "City" as "सिटी" or "Siti", so names are compared by their sound.
A name that is not close enough to exactly one option is never guessed: the patient is asked.
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher

from app.agent.language import agrees

CLOSE_ENOUGH = 0.78
CLEARLY_BETTER = 0.08

# Everyday words for a department, and spellings that the sound rules below miss. Everything else
# is matched by its name only.
_OTHER_WORDS = {
    "Sunrise Hospital": "सनराइज",
    "General Medicine": """physician, general physician, फिजिशियन, जनरल""",
    "Cardiology": """cardiologist, cardio, cardiac, heart, dil, दिल, हार्ट, कार्डियो,
        कार्डियोलॉजिस्ट""",
    "Orthopaedics": """orthopaedic, orthopedic, ortho, bone, bones, haddi, haddiyon, हड्डी, हड्डियों,
        ऑर्थो, ऑर्थोपेडिक""",
    "Paediatrics": """paediatrician, pediatrician, pediatric, child, children, kids, baby, bachcha,
        baccha, bacche, bachche, bachchon, bacchon, बच्चा, बच्चे, बच्चों, चाइल्ड, पीडियाट्रिक""",
}

_LETTERS = dict(
    zip(
        "अआइईउऊऋएऐओऔऑऍकखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसह",
        "a a i i u u ri e e o o o e k k g g n ch ch j j n t t d d n t t d d n p f b b m y r l v "
        "s s s h".split(),
        strict=True,
    )
)
_VOWEL_SIGNS = dict(zip("ािीुूृेैोौॉॅ", "a i i u u ri e e o o o e".split(), strict=True))
_NUKTA = "\u093c"
_VIRAMA = "\u094d"
_NASAL = "ंँ"


@dataclass(frozen=True)
class Match[T]:
    """What a name could mean. Only `found` is safe to use; `close` is for asking."""

    found: T | None
    close: list[T]


def find_name[T](said: str, options: Sequence[T], name_of: Callable[[T], str]) -> Match[T]:
    scored = sorted(
        ((_similarity(said, name_of(option)), option) for option in options),
        key=lambda pair: -pair[0],
    )
    if not scored or scored[0][0] < CLOSE_ENOUGH:
        return Match(None, [])
    best = scored[0][0]
    close = [option for score, option in scored if score > best - CLEARLY_BETTER]
    return Match(close[0] if len(close) == 1 else None, close)


def is_named(name: str, text: str) -> bool:
    """True if this name, or something that sounds like it, is somewhere in the text."""
    return _position(name, text) is not None


def _position(name: str, text: str) -> int | None:
    words = _words(text)
    for start in range(len(words)):
        for size in (1, 2, 3):
            part = " ".join(words[start : start + size])
            if _similarity(part, name) >= CLOSE_ENOUGH:
                return start
    return None


_ORDINALS = [
    re.compile(r"\b(first|pehl[aei]|pahl[aei])\b|पहल[ाेी]", re.IGNORECASE),
    re.compile(r"\b(second|d[ou]+sr[aei])\b|दूसर[ाेी]", re.IGNORECASE),
    re.compile(r"\b(third|t[ei]+sr[aei])\b|तीसर[ाेी]", re.IGNORECASE),
]
_LAST = re.compile(r"\b(last|aakhri|akhri)\b|आख़?िरी", re.IGNORECASE)
_ANY = re.compile(
    r"\b(any|anyone|koi bhi|kisi bhi|kahin bhi)\b|कोई भी|किसी भी|कहीं भी", re.IGNORECASE
)
_SAME = re.compile(r"\b(same|wahi|wohi|vahi|usi|isi|yahi)\b|वही|उसी|इसी|यही", re.IGNORECASE)


def was_chosen(name: str, options: Sequence[str], said: Sequence[str], our_reply: str) -> bool:
    """True if the patient named this option, or clearly picked it from our last reply.

    `said` is everything the patient said, oldest first. This stops the model from choosing for
    them, for example after a name that it could not make out.
    """
    if any(is_named(name, text) for text in said):
        return True
    last = said[-1] if said else ""
    if _ANY.search(last):
        return True
    places = {option: _position(option, our_reply) for option in options}
    offered = sorted(
        (option for option, place in places.items() if place is not None),
        key=lambda option: places[option],
    )
    if name not in offered:
        return False
    for number, ordinal in enumerate(_ORDINALS):
        if ordinal.search(last):
            return offered[number : number + 1] == [name]
    if _LAST.search(last):
        return offered[-1] == name
    return len(offered) == 1 and (agrees(last) or _SAME.search(last) is not None)


def _similarity(said: str, name: str) -> float:
    others = _OTHER_WORDS.get(name, "").split(",")
    return max(_compare(said, other) for other in (name, *others) if other.strip() or other == name)


def _compare(said: str, name: str) -> float:
    """1.0 if every word that was said sounds like a word of the name."""
    said_keys, name_keys = _keys(said), _keys(name)
    if not said_keys or not name_keys:
        return 0.0
    each = [max(_alike(a, b) for b in name_keys) for a in said_keys]
    return max(min(each), _alike("".join(said_keys), "".join(name_keys)))


def _alike(a: str, b: str) -> float:
    if a == b:
        return 1.0
    if min(len(a), len(b)) <= 3:  # Too short to be sure, such as "din" and "dil"
        return 0.0
    whole = SequenceMatcher(None, a, b).ratio()
    bones_a, bones_b = (re.sub("[aeiou]", "", key) for key in (a, b))
    return (whole + SequenceMatcher(None, bones_a, bones_b).ratio()) / 2


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z]+|[\u0900-\u0963]+", text.casefold())


def _keys(text: str) -> list[str]:
    keys = (_sound(word) for word in _words(text))
    return [key for key in keys if key and key not in _NOT_NAMES]


def _sound(word: str) -> str:
    """A rough spelling by sound, so that "Shah", "Sah" and "शाह" are the same."""
    word = _to_latin(word)
    for pattern, sound in (
        ("ph", "f"), ("sh", "s"), ("ck", "k"), ("ch", "C"), ("c(?=[eiy])", "s"), ("[cq]", "k"),
        ("C", "ch"), ("x", "ks"), ("w", "v"), ("z", "s"), ("g(?=y)", "j"), ("(?<=[bdgjkt])h", ""),
        ("pae", "pe"), ("ee|ea", "i"), ("oo|ou", "u"), ("ai|ei|ay|ey", "e"), ("au", "o"),
        ("y", "i"), ("(?<=[aeiou])h", ""), (r"(.)\1+", r"\1"), ("(?<=.{3})[ae]$", ""),

    ):  # fmt: skip
        word = re.sub(pattern, sound, word)
    return word


def _to_latin(word: str) -> str:
    if not re.search(r"[\u0900-\u097F]", word):
        return word
    word = word.replace("ज" + _NUKTA, "\u095b")
    latin = ""
    for position, letter in enumerate(word):
        following = word[position + 1 : position + 2]
        if letter in _VOWEL_SIGNS:
            latin += _VOWEL_SIGNS[letter]
        elif letter in _NASAL:
            latin += "n"
        elif letter == "\u095b" or letter in _LETTERS:
            latin += "z" if letter == "\u095b" else _LETTERS[letter]
            is_consonant = letter == "\u095b" or letter >= "क"
            silent = following in _VOWEL_SIGNS or following in (_VIRAMA, _NUKTA, "")
            if is_consonant and not silent:
                latin += "a"
    return latin


# Said around a name, but never part of one.
_NOT_NAMES = {
    _sound(word)
    for word in """hospital aspatal haspatal clinic doctor dr department vibhag specialist ji sir
    madam wala wali wale mein me main ka ki ke ko se the of in at with demo
    हॉस्पिटल अस्पताल क्लिनिक डॉक्टर डॉ डिपार्टमेंट विभाग जी सर मैडम वाला वाली वाले में का की के को
    से""".split()
}
