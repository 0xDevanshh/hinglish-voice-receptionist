import pytest

from app.booking.errors import InvalidPatientName, InvalidPhoneNumber
from app.booking.validation import normalize_name, normalize_phone


@pytest.mark.parametrize(
    "raw_phone",
    [
        "9876543210",
        "09876543210",
        "919876543210",
        "+919876543210",
        "00919876543210",
        " +91 98765-43210 ",
        "(+91) 98765.43210",
    ],
)
def test_phone_is_stored_in_one_format(raw_phone: str) -> None:
    assert normalize_phone(raw_phone) == "+919876543210"


def test_number_that_starts_with_91_is_not_shortened() -> None:
    assert normalize_phone("9198765432") == "+919198765432"


@pytest.mark.parametrize(
    "raw_phone",
    ["", "12345", "5876543210", "98765432101", "+19876543210", "98765abcde", "९८७६५४३२१०"],
)
def test_invalid_phone_is_rejected(raw_phone: str) -> None:
    with pytest.raises(InvalidPhoneNumber):
        normalize_phone(raw_phone)


def test_name_is_tidied() -> None:
    assert normalize_name("  Test   Patient ") == "Test Patient"
    assert normalize_name("टेस्ट मरीज़") == "टेस्ट मरीज़"


@pytest.mark.parametrize("raw_name", ["", "   ", "x" * 101, "bad\x00name"])
def test_invalid_name_is_rejected(raw_name: str) -> None:
    with pytest.raises(InvalidPatientName):
        normalize_name(raw_name)
