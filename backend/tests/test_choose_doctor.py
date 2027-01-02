"""Choosing a hospital, a department and a doctor. The model is fake, and the checks are real."""

from datetime import datetime
from types import SimpleNamespace

import pytest

from app.agent.conversation import Choice, Conversation
from app.agent.names import find_name, was_chosen
from app.agent.receptionist import Receptionist
from app.booking.service import CLINIC_TIMEZONE
from app.llm.base import LLMReply
from app.seed import HOSPITALS
from tests.fake_clinic import PATIENT, no_database, patch_hospitals
from tests.fake_llm import FakeLLM, call, say
from tests.test_pin import desk  # noqa: F401
from tests.test_voice import phone_call

NOW = datetime(2030, 1, 7, 8, 0, tzinfo=CLINIC_TIMEZONE)  # A Monday
PHONE = "9876543210"
CONFIRM = call("confirm_pending_action")
DEPARTMENTS = list(HOSPITALS["City Hospital"])
CITY_HEART = {"hospital": "City Hospital", "department": "Cardiology"}


def choose(**names: str) -> LLMReply:
    return call("choose_doctor", **names)


def prepare(name: str = "Asha") -> LLMReply:
    return call(
        "prepare_booking",
        date="2030-01-08",
        time="10:00",
        patient_name=name,
        patient_phone=PHONE,
    )


class Chat:
    def __init__(self) -> None:
        self.llm = FakeLLM()
        self.conversation = Conversation(PATIENT)
        self._agent = Receptionist(self.llm, no_database, clock=lambda: NOW)

    async def send(self, text: str, *steps: object) -> str:
        self.llm.add(*steps)
        reply = await self._agent.reply(self.conversation, text)
        assert not self.llm.steps, "The agent did not use every step"
        return reply

    async def choose(self, text: str, **names: str) -> dict:
        """Say something, and return what the tool told the model."""
        await self.send(text, choose(**names), say("Ji"))
        return self.llm.last_result()

    @property
    def chosen(self) -> list[str]:
        choice = self.conversation.choice
        return [p.name for p in (choice.hospital, choice.department, choice.doctor) if p]


@pytest.fixture
def clinic(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    return patch_hospitals(monkeypatch)


@pytest.fixture
def chat(clinic: SimpleNamespace) -> Chat:
    return Chat()


# Matching names


@pytest.mark.parametrize(
    ("said", "options", "expected"),
    [
        ("सिटी हॉस्पिटल", HOSPITALS, "City Hospital"),
        ("Siti", HOSPITALS, "City Hospital"),
        ("लोटस", HOSPITALS, "Lotus Hospital"),
        ("Lottus", HOSPITALS, "Lotus Hospital"),
        ("सनराइज", HOSPITALS, "Sunrise Hospital"),
        ("sun rise", HOSPITALS, "Sunrise Hospital"),
        ("Suraj", HOSPITALS, None),
        ("Apollo", HOSPITALS, None),
        ("hospital", HOSPITALS, None),
        ("कार्डियोलॉजी", DEPARTMENTS, "Cardiology"),
        ("dil ka doctor", DEPARTMENTS, "Cardiology"),
        ("orthopedics", DEPARTMENTS, "Orthopaedics"),
        ("बच्चों का डॉक्टर", DEPARTMENTS, "Paediatrics"),
        ("जनरल मेडिसिन", DEPARTMENTS, "General Medicine"),
        ("skin", DEPARTMENTS, None),
    ],
)
def test_names_are_matched_by_sound(said: str, options: list[str], expected: str | None) -> None:
    assert find_name(said, list(options), str).found == expected


def test_two_doctors_with_one_name_are_unclear() -> None:
    match = find_name("Asha", ["Dr. Asha Verma", "Dr. Asha Rao", "Dr. Rohan Mehta"], str)

    assert match.found is None
    assert match.close == ["Dr. Asha Verma", "Dr. Asha Rao"]


@pytest.mark.parametrize(
    ("answer", "picked"),
    [
        ("Lotus wala", "Lotus Hospital"),
        ("दूसरा वाला", "Lotus Hospital"),
        ("pehla", "City Hospital"),
        ("last one", "Sunrise Hospital"),
        ("haan", None),
        ("Suraj hospital", None),
    ],
)
def test_the_patient_must_pick(answer: str, picked: str | None) -> None:
    offer = "City Hospital, Lotus Hospital ya Sunrise Hospital?"
    names = list(HOSPITALS)

    assert [n for n in names if was_chosen(n, names, [answer], offer)] == (
        [picked] if picked else []
    )


# The order of the questions


@pytest.mark.anyio
async def test_one_question_at_a_time(chat: Chat, clinic: SimpleNamespace) -> None:
    result = await chat.choose("Mujhe appointment chahiye")
    assert (result["ask_for"], result["hospitals"]) == ("hospital", list(HOSPITALS))

    result = await chat.choose("City Hospital", hospital="City Hospital")
    assert (result["ask_for"], result["departments"]) == ("department", DEPARTMENTS)

    result = await chat.choose("Dil ka doctor", department="Cardiology")
    assert result["ask_for"] == "doctor"
    assert [(d["name"], d["working_days"][0]) for d in result["doctors"]] == [
        ("Dr. Arjun Menon", "Monday"),
        ("Dr. Rekha Shah", "Tuesday"),
    ]

    result = await chat.choose("Arjun Menon", doctor="Arjun Menon")
    assert result["ask_for"].startswith("day and time")
    assert result["next_working_dates_after_today"][0] == "Tuesday, 8 January 2030"

    read_back = await chat.send(f"Kal 10 baje, Asha, {PHONE}", prepare())
    for detail in ("City Hospital", "Cardiology", "Dr. Arjun Menon", "98765 43210", "8 January"):
        assert detail in read_back
    assert clinic.booked == []
    assert "City Hospital" in await chat.send("Haan", CONFIRM)
    assert clinic.booked[0]["doctor_id"] == 3
    assert chat.conversation.choice == Choice()  # The next booking starts again


@pytest.mark.anyio
async def test_everything_in_one_sentence(chat: Chat) -> None:
    read_back = await chat.send(
        f"City hospital mein cardiology mein Dr. Arjun Menon se kal 10 baje, Asha, {PHONE}",
        choose(**CITY_HEART, doctor="Arjun Menon"),
        prepare(),
    )

    assert "confirm kar doon" in read_back
    result = chat.llm.last_result()
    assert result["chosen"] == CITY_HEART | {"doctor": "Dr. Arjun Menon"}


@pytest.mark.anyio
async def test_only_the_missing_part_is_asked(chat: Chat) -> None:
    result = await chat.choose("City hospital mein cardiology ka appointment", **CITY_HEART)
    assert result["ask_for"] == "doctor"


@pytest.mark.anyio
async def test_department_first_is_remembered(chat: Chat) -> None:
    result = await chat.choose("Cardiology chahiye", department="Cardiology")
    assert (result["ask_for"], result["chosen"]) == ("hospital", {"department": "Cardiology"})

    result = await chat.choose("Lotus", hospital="Lotus Hospital")
    assert (result["ask_for"], chat.chosen) == ("doctor", ["Lotus Hospital", "Cardiology"])


@pytest.mark.anyio
async def test_a_doctor_alone_is_enough(chat: Chat) -> None:
    await chat.choose("Dr. Leela Thomas se milna hai", doctor="Leela Thomas")
    assert chat.chosen == ["Lotus Hospital", "Cardiology", "Dr. Leela Thomas"]


# Changing and unclear answers


async def ready_to_confirm(chat: Chat) -> None:
    await chat.send(
        f"City hospital, cardiology, Arjun Menon, kal 10 baje, Asha, {PHONE}",
        choose(**CITY_HEART, doctor="Arjun Menon"),
        prepare(),
    )
    assert chat.conversation.pending


@pytest.mark.anyio
async def test_new_hospital_clears_the_rest(chat: Chat, clinic: SimpleNamespace) -> None:
    await ready_to_confirm(chat)

    # The model sends the old department too, but the patient must choose it again.
    result = await chat.choose(
        "Nahi, Lotus Hospital mein", hospital="Lotus Hospital", department="Cardiology"
    )

    assert result["error"] == "patient_has_not_chosen"
    assert (result["ask_for"], chat.chosen) == ("department", ["Lotus Hospital"])
    assert chat.conversation.pending is None
    await chat.send("Haan", CONFIRM, say("Kaunsa department?"))
    assert chat.llm.last_result()["error"] == "nothing_to_confirm"
    await chat.send("Haan", prepare(), say("Kaunsa doctor?"))
    assert chat.llm.last_result()["error"] == "no_doctor_chosen"
    assert clinic.booked == []


@pytest.mark.anyio
async def test_new_department_or_doctor_clears_what_follows(chat: Chat) -> None:
    await ready_to_confirm(chat)
    await chat.choose("Rekha Shah se milna hai", doctor="Rekha Shah")
    assert chat.chosen[-1] == "Dr. Rekha Shah"
    assert chat.conversation.pending is None

    result = await chat.choose("Nahi, haddi wala department", department="Orthopaedics")
    assert (result["ask_for"], chat.chosen) == ("doctor", ["City Hospital", "Orthopaedics"])


@pytest.mark.anyio
async def test_the_same_choice_again_changes_nothing(chat: Chat) -> None:
    await ready_to_confirm(chat)
    pending = chat.conversation.pending
    await chat.choose("City Hospital hi hai na?", **CITY_HEART)
    assert chat.conversation.pending is pending
    assert len(chat.chosen) == 3


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("text", "hospital", "error"),
    [
        ("Apollo Hospital", "Apollo Hospital", "unknown_name"),
        ("Suraj Hospital", "Suraj Hospital", "unknown_name"),
        ("Suraj Hospital", "Sunrise Hospital", "patient_has_not_chosen"),  # The model guessed
    ],
)
async def test_unclear_hospital_is_asked_again(
    chat: Chat, text: str, hospital: str, error: str
) -> None:
    await chat.send("Appointment", choose(), say("City, Lotus ya Sunrise Hospital?"))

    result = await chat.choose(text, hospital=hospital)

    assert (result["error"], result["ask_for"], chat.chosen) == (error, "hospital", [])
    # Asking about one name is enough for a yes.
    await chat.send("Suraj", say("Kya aapka matlab Sunrise Hospital hai?"))
    await chat.choose("Haan ji", hospital="Sunrise Hospital")
    assert chat.chosen == ["Sunrise Hospital"]


@pytest.mark.anyio
async def test_health_problem_does_not_choose_a_department(chat: Chat) -> None:
    await chat.choose("City Hospital", hospital="City Hospital")
    result = await chat.choose("Pet mein dard rehta hai", department="General Medicine")
    assert (result["error"], chat.chosen) == ("patient_has_not_chosen", ["City Hospital"])

    await chat.send("Pata nahi", say("Kya General Medicine theek rahega?"))
    await chat.choose("Haan theek hai", department="General Medicine")
    assert chat.chosen == ["City Hospital", "General Medicine"]


@pytest.mark.anyio
async def test_doctor_from_another_hospital(chat: Chat) -> None:
    await chat.choose("City Hospital, cardiology", **CITY_HEART)

    result = await chat.choose("Dr. Deepak Reddy", doctor="Deepak Reddy")

    assert result["error"] == "doctor_works_elsewhere"
    assert "Cardiology at Lotus Hospital" in result["message"]
    assert chat.chosen == ["City Hospital", "Cardiology"]


@pytest.mark.anyio
async def test_emergency_comes_before_the_booking(chat: Chat) -> None:
    reply = await chat.send("City hospital cardiology, seene mein bahut dard ho raha hai")
    assert "112" in reply
    assert chat.chosen == []


# A whole call


@pytest.mark.anyio
async def test_whole_booking_by_voice(
    clinic: SimpleNamespace,
    desk: SimpleNamespace,  # noqa: F811
) -> None:
    async with phone_call() as phone:
        await phone.quiet()
        assert "AI assistant" in phone.speaker.started[0]
        phone.conversation.choice, phone.conversation.patient = Choice(), None

        await phone.ask("मुझे appointment चाहिए", choose(), say("City, Lotus या Sunrise Hospital?"))
        await phone.ask("लोटस हॉस्पिटल", choose(hospital="लोटस हॉस्पिटल"), say("कौन सा department?"))
        await phone.ask("बच्चों का डॉक्टर", choose(department="Paediatrics"), say("कौन से doctor?"))
        await phone.ask("नंदिनी दास", choose(doctor="Nandini Das"), say("किस दिन और समय?"))
        await phone.ask("कल सुबह 10 बजे", say("मरीज़ का नाम?"))
        await phone.ask("पूजा", say("Mobile number बताइए"))
        assert "PIN" in await phone.ask("9876543210", prepare("पूजा"))
        await phone.voice.pin_typed("4241")
        await phone.quiet()
        read_back = phone.speaker.started[-1]
        for detail in ("Lotus Hospital", "Paediatrics", "Nandini Das", "पूजा"):
            assert detail in read_back
        assert clinic.booked == []
        await phone.ask("हाँ", CONFIRM)

        [booked] = [m for m in phone.messages if m["type"] == "booked"]
        assert (booked["hospital"], booked["department"], booked["doctor"]) == (
            "Lotus Hospital",
            "Paediatrics",
            "Dr. Nandini Das",
        )
    assert len(clinic.booked) == 1
