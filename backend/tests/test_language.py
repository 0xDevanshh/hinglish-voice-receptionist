from datetime import datetime

import pytest

from app.agent.language import Language, clean_for_speech, detect_language, say_datetime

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
