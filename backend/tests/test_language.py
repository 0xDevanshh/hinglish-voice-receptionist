from datetime import datetime

import pytest

from app.agent.language import (
    _SENTENCES,
    Language,
    claims_to_hold_slot,
    clean_for_speech,
    detect_language,
    in_wrong_language,
    makes_false_promise,
    only_agrees,
    say_datetime,
)

E, HG, HI = Language.ENGLISH, Language.HINGLISH, Language.HINDI


@pytest.mark.parametrize(
    ("text", "previous", "expected"),
    [
        ("Mujhe kal appointment chahiye", E, HG),
        ("मुझे कल अपॉइंटमेंट चाहिए", E, HI),
        ("I want to see a dentist tomorrow", HG, E),
        ("Do you have a slot for the dentist?", HG, E),
        ("Rahul, 9876543210", HI, HI),
        ("yes", HG, HG),
    ],
)
def test_detect_language(text: str, previous: Language, expected: Language) -> None:
    assert detect_language(text, previous) == expected


@pytest.mark.parametrize(
    ("hour", "minute", "english", "hinglish", "hindi"),
    [
        (0, 0, "12:00 AM", "raat 12 baje", "रात 12 बजे"),
        (10, 30, "10:30 AM", "subah 10:30 baje", "सुबह 10:30 बजे"),
        (12, 0, "12:00 PM", "dopahar 12 baje", "दोपहर 12 बजे"),
        (17, 0, "5:00 PM", "shaam 5 baje", "शाम 5 बजे"),
        (21, 0, "9:00 PM", "raat 9 baje", "रात 9 बजे"),
    ],
)
def test_say_datetime(hour: int, minute: int, english: str, hinglish: str, hindi: str) -> None:
    value = datetime(2030, 1, 7, hour, minute)

    assert say_datetime(value, E) == f"Monday, 7 January 2030 at {english}"
    assert say_datetime(value, HG) == f"Monday, 7 January 2030 ko {hinglish}"
    assert say_datetime(value, HI) == f"सोमवार, 7 जनवरी 2030 को {hindi}"


def test_clean_for_speech() -> None:
    text = "**Namaste!** 😊\n- 10:00 baje\n- 10:30 baje\n1. Dr. Test"

    assert clean_for_speech(text) == "Namaste! 10:00 baje 10:30 baje Dr. Test"


@pytest.mark.parametrize(
    "text",
    ["Slot fix kar deti hoon", "Maine note kar liya", "10 बजे का slot hold कर दिया है", "Noted!"],
)
def test_slot_claims(text: str) -> None:
    assert claims_to_hold_slot(text)


@pytest.mark.parametrize(
    "text", ["10 baje ka slot khaali hai", "किस समय पर रखना चाहेंगे?", "Kya main confirm kar doon?"]
)
def test_not_slot_claims(text: str) -> None:
    assert not claims_to_hold_slot(text)


@pytest.mark.parametrize(
    ("text", "language", "wrong"),
    [
        ("मैं मदद कर सकती हूँ।", E, True),
        ("Aap kaunsa time chahenge?", E, True),
        ("Ji", E, False),
        ("10:30 is free. What is your name?", E, False),
        ("What is your name?", HG, True),
        ("Apna naam bataiye.", HG, False),
        ("Apna naam bataiye, aap kab aana chahenge?", HI, True),
        ("अपना phone number बताइए।", HI, False),
    ],
)
def test_wrong_language(text: str, language: Language, wrong: bool) -> None:
    assert in_wrong_language(text, language) is wrong


@pytest.mark.parametrize(
    "text",
    [
        "Aapko jald hi iski details mil jayengi.",
        "आपको जल्द ही इसकी जानकारी मिल जाएगी।",
        "Main aapko SMS bhej dungi.",
        "You will receive a confirmation message shortly.",
        "We will call you back soon.",
        "Clinic aapko call karega.",
        "मैं आपको reminder भेज दूँगी।",
    ],
)
def test_false_promises(text: str) -> None:
    assert makes_false_promise(f"Ji. {text}")


@pytest.mark.parametrize(
    "text",
    [
        "Hum SMS nahi bhejte, lekin aapki appointment save ho gayi hai.",
        "Apna phone number bataiye.",
        "Yeh emergency ho sakti hai. Abhi 112 par call kijiye.",
        "Dr. Asha Verma Monday ko mil sakti hain.",
        "आपकी अपॉइंटमेंट बुक हो गई है।",
        "I will book Asha with Dr. Verma on Tuesday.",
    ],
)
def test_normal_replies_are_not_promises(text: str) -> None:
    assert not makes_false_promise(text)


@pytest.mark.parametrize("sentence", _SENTENCES)
def test_our_own_sentences_promise_nothing(sentence: str) -> None:
    for text in _SENTENCES[sentence].values():
        assert not makes_false_promise(text)


@pytest.mark.parametrize(
    "text", ["Haan ji, confirm kar dijiye.", "Confirm कर दीजिए।", "हाँ जी", "OK"]
)
def test_only_agrees(text: str) -> None:
    assert only_agrees(text)


@pytest.mark.parametrize("text", ["Haan, 11 baje", "confirm mat karo", "Cancel kar do", "", "?"])
def test_more_than_agreement(text: str) -> None:
    assert not only_agrees(text)
