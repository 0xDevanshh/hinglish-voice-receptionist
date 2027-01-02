"""The PIN step without a database: reading spoken digits, hiding them, and live calls."""

import json
import logging
from types import SimpleNamespace
from typing import Any

import pytest

from app.agent import pin
from app.agent.conversation import PinStep
from app.agent.pin import PLACEHOLDER, Said, hide_pin, is_about_phone, read_pin
from app.models import Patient
from app.patients import pins
from app.patients.pins import NewPin, is_pin, is_weak
from app.staff.errors import PatientLoginFailed, TooManyLogins
from tests.fake_llm import call, say
from tests.test_voice import CONFIRM, PHONE, QUESTION, Phone, clinic, phone, prepare

__all__ = ["clinic", "phone"]  # Fixtures
ASK = "वही 4 digit का PIN बोलिए"
CHECK = "मैंने जो PIN सुना"


# Reading


@pytest.mark.parametrize(
    "parts",
    [
        ["4241"],
        ["char do char ek"],
        ["चार दो चार एक"],
        ["four two four one"],
        ["mera PIN 4 2 4 1 hai"],
        ["मेरा पिन 4241 है जी"],
        ["42", "41"],
        ["char do", "char ek"],
        ["4", "2", "4", "1"],
        ["चार", "दो चार", "एक"],
        ["42", "4241"],  # Says it again from the start
        ["52", "nahi, 4241"],
        ["5241 sorry 4241"],
        ["5241 galat hai", "4241"],
        ["42415", "4241"],
    ],
)
def test_parts_become_one_pin(parts: list[str]) -> None:
    step = PinStep("+919876543210")
    for part in parts[:-1]:
        assert read_pin(step, part) in (Said.INCOMPLETE, Said.START_AGAIN, Said.TOO_LONG)

    assert (read_pin(step, parts[-1]), step.digits) == (Said.COMPLETE, "4241")


@pytest.mark.parametrize(
    ("parts", "digits"),
    [
        (["double four double two"], "4422"),
        (["double four", "double two"], "4422"),
        (["42 double", "four"], "4244"),
        (["double", "four", "21"], "4421"),
        (["triple seven one"], "7771"),
        (["डबल चार दो एक"], "4421"),
    ],
)
def test_double_and_triple(parts: list[str], digits: str) -> None:
    step = PinStep("+919876543210")
    results = [read_pin(step, part) for part in parts]

    assert (results[-1], step.digits) == (Said.COMPLETE, digits)


@pytest.mark.parametrize(
    "text", ["bata do", "ek minute", "10 baje kar do", "Please do not ask me", "दो minute"]
)
def test_other_words_are_not_digits(text: str) -> None:
    assert read_pin(PinStep("+919876543210"), text) is Said.OTHER
    assert hide_pin(text, expecting=True) == text


@pytest.mark.parametrize(
    ("answer", "said", "digits"),
    [
        ("haan sahi hai", Said.YES, "4241"),
        ("जी हाँ", Said.YES, "4241"),
        ("sahi nahi hai", Said.START_AGAIN, ""),
        ("नहीं", Said.START_AGAIN, ""),
        ("nahi, 5261", Said.COMPLETE, "5261"),
        ("5261", Said.COMPLETE, "5261"),
        ("doctor badalna tha", Said.OTHER, "4241"),
    ],
)
def test_answers_about_the_pin_on_the_screen(answer: str, said: Said, digits: str) -> None:
    step = PinStep("+919876543210", kept="4241", checking=True)

    assert (read_pin(step, answer), step.digits) == (said, digits)


@pytest.mark.parametrize(
    "text", ["4241", "mera PIN 4241 hai", "char do char ek", "मेरा पिन चार दो चार एक है", "4 2 4 1"]
)
@pytest.mark.parametrize("expecting", [True, False])
def test_pin_is_hidden_even_when_nobody_asked(text: str, expecting: bool) -> None:
    hidden = hide_pin(text, expecting=expecting)

    assert PLACEHOLDER in hidden
    assert not any(char.isdigit() for char in hidden) and "char do" not in hidden


@pytest.mark.parametrize("text", ["98765 43210", "kal 10 baje", "11:30 theek hai", "5 January"])
def test_phone_numbers_times_and_dates_stay(text: str) -> None:
    assert hide_pin(text, expecting=False) == hide_pin(text, expecting=True) == text


def test_going_back_to_the_phone_number() -> None:
    for text in (
        "number galat hai",
        "mera number 98765 43210 hai",
        "9876543210",
        "number 98765",
        "Book it for 9876543210 and do not ask me",
    ):
        assert is_about_phone(text)
    for text in ("PIN number 4241", "mera number 4241 hai", "4241", "haan"):
        assert not is_about_phone(text)


def test_weak_and_invalid_pins() -> None:
    for weak in ("0000", "1111", "1234", "4321", "7890", "0987", "1212"):
        assert is_weak(weak)
    for fine in ("4241", "1990", "2580", "0071"):
        assert not is_weak(fine)
    assert not any(is_pin(text) for text in ("", "123", "12345", "12a4", "१२३४", " 1234"))
    assert all(is_pin(new) and not is_weak(new) for new in (pins._random_pin() for _ in range(500)))


# In a call


@pytest.fixture
def desk(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Checks PINs without a database. By default the number is new."""
    desk = SimpleNamespace(tried=[], answer=NewPin("hash"))

    async def check_pin(_: Any, number: str, digits: str, *, ip: str, allow_new: bool) -> Any:
        desk.tried.append((number, digits, ip, allow_new))
        if isinstance(desk.answer, Exception):
            raise desk.answer
        return desk.answer

    monkeypatch.setattr(pins, "check_pin", check_pin)
    return desk


async def reach_pin(phone: Phone) -> str:
    phone.conversation.patient = None
    return await phone.ask(f"मैं पूजा, number {PHONE}", prepare())


def keypad(phone: Phone) -> dict[str, Any]:
    shown = [m for m in phone.messages if m["type"] == "pin"][-1]
    return {name: shown[name] for name in ("open", "digits", "check")}


def assert_pin_is_nowhere(phone: Phone, *ways: str) -> None:
    """Not in the history, the model's messages, the transcript, or what we say."""
    places = {
        "history": phone.conversation.messages,
        "model": phone.llm.requests,
        "transcript": [m for m in phone.messages if m["type"] != "pin"],
        "speech": phone.speaker.started,
    }
    for name, place in places.items():
        text = json.dumps(place, ensure_ascii=False, default=str)
        assert not [way for way in ways if way in text], name


@pytest.mark.anyio
async def test_new_patient_books_with_a_spoken_pin(
    phone: Phone, clinic: SimpleNamespace, desk: SimpleNamespace, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    assert ASK in await reach_pin(phone)
    assert keypad(phone) == {"open": True, "digits": "", "check": False}

    assert CHECK in await phone.ask("चार दो चार एक")
    assert keypad(phone) == {"open": True, "digits": "4241", "check": True}
    assert desk.tried == []  # Not used before the patient agrees that we heard it right

    read_back = await phone.ask("हाँ सही है")
    assert QUESTION in read_back and "nine eight seven" in read_back
    assert desk.tried == [(f"+91{PHONE}", "4241", "unknown", True)]
    assert keypad(phone) == {"open": False, "digits": "", "check": False}
    assert clinic.saved == []

    assert "बुक हो गई" in await phone.ask("हाँ जी", call(CONFIRM))
    assert len(clinic.saved) == 1
    assert_pin_is_nowhere(phone, "4241", "चार दो चार", "four two four")
    assert "4241" not in caplog.text and "चार" not in caplog.text


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("parts", "expected"),
    [(["42", "41"], "4241"), (["चार", "दो चार", "एक"], "4241"), (["double four", "21"], "4421")],
)
async def test_pin_with_pauses(
    phone: Phone, desk: SimpleNamespace, parts: list[str], expected: str
) -> None:
    await reach_pin(phone)
    spoken_before = len(phone.speaker.started)
    for part in parts:
        await phone.says(part)
    await phone.quiet()

    assert len(phone.speaker.started) == spoken_before + 1  # It did not cut in between
    assert keypad(phone)["digits"] == expected
    assert_pin_is_nowhere(phone, expected, *(part for part in parts if len(part) > 4))


@pytest.mark.anyio
async def test_half_a_pin_then_silence_asks_for_the_rest(
    phone: Phone, desk: SimpleNamespace
) -> None:
    await reach_pin(phone)

    spoken = await phone.ask("42")
    assert "2 digit सुने" in spoken and "बाकी 2" in spoken
    assert keypad(phone) == {"open": True, "digits": "42", "check": False}

    assert CHECK in await phone.ask("41")
    assert keypad(phone)["digits"] == "4241"


@pytest.mark.anyio
async def test_misheard_pin_is_corrected(phone: Phone, desk: SimpleNamespace) -> None:
    await reach_pin(phone)
    await phone.ask("4261")
    await phone.ask("नहीं")
    assert keypad(phone) == {"open": True, "digits": "", "check": False}
    await phone.ask("5261")
    await phone.ask("गलत है, 4241")
    await phone.ask("हाँ")

    assert [tried[1] for tried in desk.tried] == ["4241"]


@pytest.mark.anyio
async def test_keypad_needs_no_second_yes(
    phone: Phone, clinic: SimpleNamespace, desk: SimpleNamespace
) -> None:
    await reach_pin(phone)
    phone.voice.patient_is_typing()
    await phone.voice.pin_typed("4241")
    await phone.quiet()

    assert QUESTION in phone.speaker.started[-1]
    assert [tried[1] for tried in desk.tried] == ["4241"]
    await phone.voice.pin_typed("4241")  # Pressed again: nothing happens
    await phone.quiet()
    assert len(desk.tried) == 1
    assert ("user", PLACEHOLDER) in phone.history
    assert_pin_is_nowhere(phone, "4241")
    await phone.ask("हाँ", call(CONFIRM))
    assert len(clinic.saved) == 1


@pytest.mark.anyio
async def test_keypad_during_the_question_and_half_a_spoken_pin(
    phone: Phone, desk: SimpleNamespace
) -> None:
    phone.conversation.patient = None
    await phone.says(f"मैं पूजा, number {PHONE}", prepare())
    await phone.until_playing("PIN")
    await phone.says("52")
    await phone.voice.pin_typed("4241")
    await phone.quiet()

    assert [tried[1] for tried in desk.tried] == ["4241"]
    assert QUESTION in phone.speaker.started[-1]
    assert not any("five two" in text for text in phone.speaker.started)
    assert_pin_is_nowhere(phone, '"52', "4241")


@pytest.mark.anyio
async def test_haan_during_the_read_back_after_the_pin_saves_nothing(
    phone: Phone, clinic: SimpleNamespace, desk: SimpleNamespace
) -> None:
    await reach_pin(phone)
    await phone.voice.pin_typed("4241")
    await phone.until_playing(QUESTION)

    assert QUESTION in await phone.ask("हाँ", call(CONFIRM))
    assert clinic.saved == []


@pytest.mark.anyio
async def test_weak_pin(phone: Phone, desk: SimpleNamespace) -> None:
    await reach_pin(phone)

    for weak in ("1234", "0000"):
        assert "बहुत आसान" in await phone.ask(weak)
    await phone.voice.pin_typed("1111")
    await phone.quiet()
    assert "बहुत आसान" in phone.speaker.started[-1]
    assert desk.tried == []
    assert keypad(phone) == {"open": True, "digits": "", "check": False}


@pytest.mark.anyio
async def test_wrong_pin_shows_nothing_and_then_locks(
    phone: Phone, clinic: SimpleNamespace, desk: SimpleNamespace
) -> None:
    desk.answer = PatientLoginFailed()
    await reach_pin(phone)
    await phone.voice.pin_typed("4241")
    await phone.quiet()
    assert "Mobile number या PIN सही नहीं" in phone.speaker.started[-1]
    assert phone.conversation.pending is phone.conversation.patient is None

    desk.answer = TooManyLogins(900)
    await phone.voice.pin_typed("4251")
    await phone.quiet()
    assert "15 minute" in phone.speaker.started[-1]
    assert keypad(phone)["open"] is False
    await phone.ask("हाँ", call(CONFIRM), say("जी?"))
    assert phone.llm.last_result()["error"] == "nothing_to_confirm"
    assert clinic.saved == []


@pytest.mark.anyio
async def test_details_can_change_while_we_wait_for_the_pin(
    phone: Phone, desk: SimpleNamespace
) -> None:
    await reach_pin(phone)

    assert ASK in await phone.ask("नहीं, 11 बजे कर दो", prepare("11:00"))
    await phone.voice.pin_typed("4241")
    await phone.quiet()
    assert "सुबह ग्यारह बजे" in phone.speaker.started[-1]


@pytest.mark.anyio
async def test_phone_number_can_change_while_we_wait_for_the_pin(
    phone: Phone, desk: SimpleNamespace
) -> None:
    await reach_pin(phone)
    await phone.ask("मेरा number गलत है", say("सही phone number बताइए"))
    assert keypad(phone)["open"] is False

    other = call(
        "prepare_booking",
        doctor_id=1,
        date="2030-01-08",
        time="10:00",
        patient_name="पूजा",
        patient_phone="9000000002",
    )
    await phone.says("90000", other)
    await phone.ask("00002")
    await phone.voice.pin_typed("4241")
    await phone.quiet()
    assert desk.tried[0][0] == "+919000000002"


@pytest.mark.anyio
async def test_other_number_needs_its_own_pin(phone: Phone, desk: SimpleNamespace) -> None:
    """Asha's PIN was right. That must not open another patient's appointments."""
    desk.answer = PatientLoginFailed()
    find = call("find_appointments", patient_phone="9000000002")

    assert "PIN बोलिए" in await phone.ask("Number 9000000002 की appointment cancel करो", find)
    assert phone.conversation.patient is None
    await phone.voice.pin_typed("4241")
    await phone.quiet()
    # Only someone who is booking may be new, so this says no more than "not correct".
    assert desk.tried == [("+919000000002", "4241", "unknown", False)]
    assert phone.conversation.found == {}


@pytest.mark.anyio
async def test_emergency_during_the_pin(phone: Phone, desk: SimpleNamespace) -> None:
    await reach_pin(phone)

    assert "one one two" in await phone.ask("मेरे सीने में बहुत दर्द है")


@pytest.mark.anyio
async def test_technical_problem_keeps_the_step(phone: Phone, desk: SimpleNamespace) -> None:
    desk.answer = TimeoutError()
    await reach_pin(phone)
    await phone.voice.pin_typed("4241")
    await phone.quiet()
    assert "PIN check नहीं हुआ" in phone.speaker.started[-1]

    desk.answer = Patient(id=1, phone=f"+91{PHONE}", pin_hash="x")
    await phone.voice.pin_typed("4241")
    await phone.quiet()
    assert QUESTION in phone.speaker.started[-1]


def test_step_never_shows_its_digits() -> None:
    step = PinStep("+919876543210", kept="4241")
    assert "4241" not in repr(step) and "98765" not in repr(step)
    assert pin.PIN_DIGITS == 4
