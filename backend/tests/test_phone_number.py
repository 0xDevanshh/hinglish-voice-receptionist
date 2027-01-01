import pytest

from app.voice.phone_number import PhoneNumberCollector, Problem


@pytest.mark.parametrize(
    "parts",
    [
        ["98765", "43210"],
        ["mera number 987", "654", "3210 hai"],
        ["नौ आठ सात", "छह पाँच चार", "तीन दो एक शून्य"],
        ["मेरा नंबर है 9", "8", "7654", "3210"],
        ["98765", "98765 43210"],  # Says it again from the start
        ["98764", "नहीं, 98765", "43210"],
        ["98764 sorry 98765", "43210"],
        ["98764", "गलत है, फिर से, 9876543210"],
        ["98765.", "ji 43210."],
    ],
)
def test_parts_become_one_number(parts: list[str]) -> None:
    collector = PhoneNumberCollector()
    for part in parts[:-1]:
        assert collector.take(part, asked=True).problem is Problem.INCOMPLETE

    heard = collector.take(parts[-1], asked=True)

    assert heard.problem is None
    assert heard.digits == "9876543210"
    assert heard.text.endswith("9876543210")
    assert collector.kept == ""


@pytest.mark.parametrize(
    ("parts", "digits"),
    [
        (["double nine 8", "77665", "54"], "9987766554"),
        (["99 double", "eight 77", "6655"], "9988776655"),
        (["0 98765", "43210"], "09876543210"),
        (["91 98765 4", "3210"], "919876543210"),
    ],
)
def test_repeated_digits_and_prefixes(parts: list[str], digits: str) -> None:
    collector = PhoneNumberCollector()
    heard = [collector.take(part, asked=True) for part in parts]

    assert heard[-1].digits == digits
    assert heard[-1].problem is None


def test_start_again_forgets_the_digits_but_not_the_name() -> None:
    collector = PhoneNumberCollector()
    collector.take("मैं पूजा, number 98764", asked=True)

    assert collector.take("नहीं, गलत है", asked=True).problem is Problem.START_AGAIN
    heard = collector.take("9876543210", asked=True)

    assert heard.digits == "9876543210"
    assert "पूजा" in heard.text and "98764 " not in heard.text


def test_too_many_digits() -> None:
    collector = PhoneNumberCollector()
    collector.take("98765", asked=True)

    assert collector.take("4321056", asked=True).problem is Problem.TOO_LONG
    assert collector.take("9876543210", asked=True).digits == "9876543210"


def test_other_words_keep_the_digits_for_later() -> None:
    collector = PhoneNumberCollector()
    collector.take("98765", asked=True)

    assert collector.take("एक minute रुकिए", asked=True).text == "एक minute रुकिए"
    assert collector.take("43210", asked=True).digits == "9876543210"


@pytest.mark.parametrize("text", ["बता दो", "haan likh do", "रुको, लिख दो।"])
def test_please_do_is_not_the_digit_two(text: str) -> None:
    collector = PhoneNumberCollector()
    collector.take("98765", asked=True)

    assert collector.take(text, asked=True).problem is None
    assert collector.take("43210", asked=True).digits == "9876543210"


@pytest.mark.parametrize(
    "text", ["कल 10 बजे", "10:30", "2030", "मेरी उम्र 45 है", "do baje", "सीने में दर्द है, number 98765"]
)
def test_other_numbers_are_left_alone(text: str) -> None:
    heard = PhoneNumberCollector().take(text, asked=False)

    assert heard.problem is None
    assert heard.text == text


def test_time_after_an_abandoned_number_is_not_joined() -> None:
    collector = PhoneNumberCollector()
    collector.take("98765", asked=True)

    assert collector.take("11", asked=False).text == "11"
