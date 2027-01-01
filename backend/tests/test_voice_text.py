import pytest

from app.agent.language import Language, refuses
from app.agent.numbers import write_spoken_digits
from app.agent.safety import sounds_like_emergency
from app.voice.speech import for_speech, part_heard


@pytest.mark.parametrize(
    ("spoken", "written"),
    [
        ("number double nine eight seven 65 triple zero one", "number 9987650001"),
        ("नौ आठ सात छह पाँच चार तीन दो एक शून्य", "9876543210"),
        ("मेरा नंबर डबल नाइन एट सेवन है", "मेरा नंबर 9987 है"),
        ("ninety eight seventy six five four 3210", "9876543210"),
        ("98765, 43210", "98765, 43210"),
        ("do baje ek appointment", "do baje ek appointment"),
        ("कल दस बजे", "कल दस बजे"),
    ],
)
def test_spoken_digits(spoken: str, written: str) -> None:
    assert write_spoken_digits(spoken) == written


@pytest.mark.parametrize(
    ("text", "language", "speech"),
    [
        ("98765 43210", Language.HINDI, "nine eight seven, six five four, three two one zero"),
        ("सोमवार, 7 जनवरी 2030 को सुबह 10 बजे", Language.HINDI, "सोमवार, 7 जनवरी को सुबह दस बजे"),
        ("दोपहर 2:30 बजे", Language.HINDI, "दोपहर ढाई बजे"),
        ("सुबह 10:30 या 11:00", Language.HINDI, "सुबह साढ़े दस बजे या ग्यारह बजे"),
        ("डॉ. नेहा", Language.HINDI, "डॉक्टर नेहा"),
        ("Dr. Neha Iyer (Demo) at 14:00", Language.ENGLISH, "Doctor Neha Iyer at 2 PM"),
        ("Call 112 now", Language.ENGLISH, "Call one one two now"),
    ],
)
def test_for_speech(text: str, language: Language, speech: str) -> None:
    assert for_speech(text, language) == speech


def test_part_heard_never_claims_the_whole_sentence() -> None:
    text = "one two three four five six seven eight nine ten"

    assert part_heard(text, text, 0) == ""
    assert part_heard(text, text, 2) == "one two three four five …"
    assert part_heard(text, text, 60).endswith("nine …")


@pytest.mark.parametrize("text", ["nahi", "नहीं, ग्यारह बजे", "confirm mat karo", "हाँ मत करो", "No"])
def test_clear_refusals(text: str) -> None:
    assert refuses(text)


@pytest.mark.parametrize(
    "text", ["haan", "हाँ जी", "haan, koi dikkat nahi", "yes", "मेरा नाम नायरा है"]
)
def test_not_refusals(text: str) -> None:
    assert not refuses(text)


@pytest.mark.parametrize(
    "text",
    ["सीने में दर्द है", "chest में बहुत pain है", "heart attack", "हार्ट अटैक", "साँस नहीं आ रही",
     "साँस लेने में problem", "saans nahi aa rahi", "blood नहीं रुक रहा, bleeding बहुत है"],
)  # fmt: skip
def test_emergencies_in_any_script(text: str) -> None:
    assert sounds_like_emergency(text)


@pytest.mark.parametrize("text", ["दाँत में दर्द है", "पेट में pain है", "कल का slot चाहिए"])
def test_not_emergencies(text: str) -> None:
    assert not sounds_like_emergency(text)
