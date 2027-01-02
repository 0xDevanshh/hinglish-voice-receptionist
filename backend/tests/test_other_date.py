"""An action for another date needs the patient's agreement, in text and in voice."""

from datetime import datetime
from types import SimpleNamespace

import pytest

from app.agent.conversation import Conversation
from app.agent.receptionist import Receptionist
from app.booking.service import CLINIC_TIMEZONE
from app.llm.base import LLMReply
from tests.dashboard import choice_of
from tests.fake_clinic import PATIENT, VERMA, no_database, patch_clinic
from tests.fake_llm import FakeLLM, call, say
from tests.test_voice import phone_call

pytestmark = pytest.mark.anyio

NOW = datetime(2030, 1, 7, 8, 0, tzinfo=CLINIC_TIMEZONE)  # A Monday
PHONE = "9876543210"
CONFIRM = call("confirm_pending_action")
FIND = call("find_appointments", patient_phone=PHONE)
KINDS = ["book", "reschedule"]


def prepare(kind: str, day: int) -> LLMReply:
    date = f"2030-01-{day:02}"
    if kind == "reschedule":
        return call("prepare_reschedule", appointment_number=1, new_date=date, new_time="10:00")
    return call(
        "prepare_booking",
        date=date,
        time="10:00",
        patient_name="Asha",
        patient_phone=PHONE,
    )


@pytest.fixture
def clinic(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    return patch_clinic(monkeypatch)


class Chat:
    def __init__(self) -> None:
        self.llm = FakeLLM()
        self.conversation = Conversation(PATIENT, choice=choice_of(VERMA))
        self.agent = Receptionist(self.llm, no_database, clock=lambda: NOW)

    async def send(self, text: str, *steps: object) -> str:
        self.llm.add(*steps)
        reply = await self.agent.reply(self.conversation, text)
        assert not self.llm.steps, "The agent did not use every step"
        return reply

    async def start(self, kind: str) -> None:
        await self.send(
            f"Main Asha, number {PHONE}", *([FIND] if kind != "book" else []), say("Ji")
        )


@pytest.fixture
def chat(clinic: SimpleNamespace) -> Chat:
    return Chat()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    ("asked", "reason"),
    [("Sunday", "Sunday, 13 January ko Dr. Asha Verma available nahi"), ("Friday", "slot khaali")],
)
async def test_closed_or_full_day_needs_agreement(
    chat: Chat, clinic: SimpleNamespace, kind: str, asked: str, reason: str
) -> None:
    await chat.start(kind)

    question = await chat.send(f"{asked} ko 10 baje chahiye", prepare(kind, 12))
    assert reason in question
    assert "Saturday, 12 January 2030 ko subah 10 baje" in question
    assert chat.conversation.pending is None

    read_back = await chat.send("Haan, theek hai", prepare(kind, 12))
    assert "confirm kar doon" in read_back
    assert clinic.booked == clinic.moved == []
    await chat.send("Haan", CONFIRM)
    assert len(clinic.booked if kind == "book" else clinic.moved) == 1


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("answer", ["Nahi", "Kitni fees hai?", "Sunday hi chahiye"])
async def test_other_date_stays_blocked_without_a_yes(chat: Chat, kind: str, answer: str) -> None:
    await chat.start(kind)
    await chat.send("Sunday ko 10 baje", prepare(kind, 12))

    assert "theek rahega" in await chat.send(answer, prepare(kind, 12))
    assert chat.conversation.pending is None


async def test_model_may_explain_the_change_itself(chat: Chat) -> None:
    look = call("get_free_slots", date="2030-01-13")
    await chat.send("Sunday ko aana hai", look, say("Sunday ko clinic band hai. Saturday chalega?"))

    assert "confirm kar doon" in await chat.send(f"Haan, Asha, {PHONE}", prepare("book", 12))


@pytest.mark.parametrize("text", ["Saturday ko 10 baje free hai.", "Sunday band hai."])
async def test_half_an_explanation_is_not_enough(chat: Chat, text: str) -> None:
    await chat.send("Sunday ko aana hai", say(text))

    assert "theek rahega" in await chat.send(f"Haan, Asha, {PHONE}", prepare("book", 12))


async def test_patient_can_name_the_new_date(chat: Chat) -> None:
    await chat.start("book")
    await chat.send("Sunday ko aana hai", say("Sunday band hai. Kis din aana chahenge?"))

    assert "confirm kar doon" in await chat.send("Saturday 10 baje", prepare("book", 12))


async def test_unknown_words_use_the_date_that_was_looked_up(chat: Chat) -> None:
    await chat.start("book")
    look = call("get_free_slots", date="2030-01-13")

    question = await chat.send("Chhutti wale din aana hai", look, prepare("book", 12))

    assert "Sunday, 13 January" in question


async def test_a_yes_in_english(chat: Chat) -> None:
    await chat.start("book")

    question = await chat.send("I want to come on Sunday please", prepare("book", 12))

    assert question.startswith("Dr. Asha Verma is not available on Sunday, 13 January.")
    assert "Shall I confirm" in await chat.send("Yes, please do that", prepare("book", 12))


@pytest.mark.parametrize("kind", KINDS)
async def test_voice_asks_before_using_another_date(clinic: SimpleNamespace, kind: str) -> None:
    async with phone_call() as phone:
        await phone.quiet()
        await phone.ask(f"मैं आशा, number {PHONE}", *([FIND] if kind != "book" else []), say("जी"))

        question = await phone.ask("रविवार को 10 बजे", prepare(kind, 12))
        assert "रविवार, 13 जनवरी को" in question and "उपलब्ध नहीं" in question
        assert phone.conversation.pending is None

        assert "क्या मैं इसे" in await phone.ask("हाँ जी", prepare(kind, 12))


async def test_voice_yes_during_the_question_does_not_count(clinic: SimpleNamespace) -> None:
    async with phone_call() as phone:
        await phone.quiet()
        await phone.ask(f"मैं आशा, number {PHONE}", say("जी"))
        await phone.says("संडे को 10 बजे", prepare("book", 12))
        await phone.until_playing("उपलब्ध नहीं")
        await phone.says("हाँ ठीक है", prepare("book", 12))
        await phone.quiet()

        assert "उपलब्ध नहीं" in phone.speaker.started[-1]  # Asked again
        assert phone.conversation.pending is None


async def book(chat: Chat) -> None:
    await chat.start("book")
    await chat.send("Kal 10 baje", prepare("book", 8))
    assert "book ho gayi" in await chat.send("Haan", CONFIRM)


async def test_repeated_confirmation_gets_one_short_answer(
    chat: Chat, clinic: SimpleNamespace
) -> None:
    await book(chat)

    # There are no steps for the model, so it is not even asked.
    for text in ("Confirm kar dijiye", "Haan ji, confirm kar do"):
        assert await chat.send(text) == "Ji, aapki appointment book ho chuki hai."
    assert len(clinic.booked) == 1


async def test_yes_to_a_later_question_goes_to_the_model(chat: Chat) -> None:
    await book(chat)
    await chat.send("Ek aur appointment chahiye", say("Dr. Asha Verma ke saath?"))

    assert await chat.send("Haan ji", say("Kis din?")) == "Kis din?"


async def test_promise_is_rewritten_or_removed(chat: Chat) -> None:
    promise = say("Theek hai. Aapko SMS mil jayega.")

    assert await chat.send("Shukriya", promise, say("Dhanyavaad.")) == "Dhanyavaad."
    assert await chat.send("Shukriya", promise, promise) == "Theek hai."


async def test_voice_second_half_of_a_yes_is_not_answered_twice(clinic: SimpleNamespace) -> None:
    async with phone_call() as phone:
        await phone.quiet()
        await phone.ask(f"मैं आशा, number {PHONE}", say("जी"))
        await phone.ask("कल 10 बजे", prepare("book", 8))
        await phone.says("हाँ जी", CONFIRM)
        await phone.until_playing("बुक हो गई")
        await phone.says("confirm कर दीजिए")
        await phone.quiet()

        # The interrupted result is said again, and nothing else.
        assert "बुक हो गई" in phone.speaker.started[-1]
        assert not [text for text in phone.speaker.started if "बुक हो चुकी" in text]
        assert len(clinic.booked) == 1
