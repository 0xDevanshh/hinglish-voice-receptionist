"""The agent with a fake model. The booking rules and the database are real."""

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.conversation import Conversation, Patient
from app.agent.receptionist import MAX_TOOL_CALLS, Receptionist, ReceptionistUnavailable
from app.booking import service
from app.booking.service import CLINIC_TIMEZONE
from app.llm.base import LLMRateLimited, LLMReply, LLMTimeout, ToolCall
from app.models import Appointment, AppointmentStatus, Doctor
from app.staff import reports
from tests.dashboard import add_patient, choice_of
from tests.fake_clinic import PATIENT, VERMA
from tests.fake_llm import FakeLLM, call, say

pytestmark = pytest.mark.anyio

NOW = datetime(2030, 1, 7, 8, 0, tzinfo=CLINIC_TIMEZONE)  # A Monday
PHONE = "9876543210"
DETAILS = "Kal 10 baje appointment chahiye"


class Chat:
    """One patient talking to the agent."""

    def __init__(
        self,
        open_session: Callable[[], AsyncSession],
        patient: Patient = PATIENT,
        doctor: Doctor = VERMA,
    ) -> None:
        self.llm = FakeLLM()
        self.conversation = Conversation(patient)
        self._choice = choice_of(doctor)
        self._agent = Receptionist(self.llm, open_session, clock=lambda: NOW)

    async def send(self, text: str, *steps: object) -> str:
        if self.conversation.choice.doctor is None:  # These tests start after choosing one
            self.conversation.choice = self._choice
        self.llm.add(*steps)
        reply = await self._agent.reply(self.conversation, text)
        assert not self.llm.steps, "The agent did not use every step"
        return reply


def broken_database() -> AsyncSession:
    raise OperationalError("hidden-value", {}, Exception("hidden-value"))


@pytest.fixture
def offline_chat() -> Chat:
    return Chat(broken_database)


@pytest.fixture
async def chat(sessions: async_sessionmaker[AsyncSession], doctor: Doctor) -> Chat:
    return Chat(sessions, replace(PATIENT, id=await add_patient(sessions)), doctor)


def prepare(doctor: Doctor, time: str = "10:00", **changes: object) -> LLMReply:
    details = {
        "date": "2030-01-08",
        "time": time,
        "patient_name": "Asha",
        "patient_phone": PHONE,
    }
    return call("prepare_booking", **(details | changes))


async def booked_times(sessions: async_sessionmaker[AsyncSession]) -> list[str]:
    async with sessions() as session:
        rows = await session.scalars(
            select(Appointment.start_time)
            .where(Appointment.status == AppointmentStatus.BOOKED)
            .order_by(Appointment.start_time)
        )
        return [f"{row.astimezone(CLINIC_TIMEZONE):%d %H:%M}" for row in rows]


async def book_directly(
    sessions: async_sessionmaker[AsyncSession],
    doctor: Doctor,
    hour: int,
    patient_id: int | None = None,
    name: str = "Asha",
) -> None:
    async with sessions() as session:
        await service.book_appointment(
            session,
            doctor_id=doctor.id,
            patient_name=name,
            patient_phone=PHONE,
            patient=patient_id,
            start_time=datetime(2030, 1, 8, hour, tzinfo=CLINIC_TIMEZONE),
            now=NOW,
        )


# The loop, without a database


async def test_plain_reply_is_cleaned(offline_chat: Chat) -> None:
    assert await offline_chat.send("Hello", say("**Namaste!** 😊")) == "Namaste!"


async def test_current_time_is_sent_every_turn(offline_chat: Chat) -> None:
    await offline_chat.send("Hello", say("Ji"))

    system = offline_chat.llm.requests[0][0]
    assert system["role"] == "system"
    assert "Monday, 7 January 2030, 08:00" in system["content"]
    assert "2030-01-08 is Tuesday, 8 January 2030, tomorrow (kal)" in system["content"]


@pytest.mark.parametrize(
    ("name", "arguments", "expected"),
    [
        ("drop_tables", "{}", {"error": "unknown_tool"}),
        ("get_free_slots", "not json", {"error": "invalid_arguments", "fields": ["arguments"]}),
        (
            "get_free_slots",
            '{"after": "x", "date": "kal"}',
            {"error": "invalid_arguments", "fields": ["after", "date"]},
        ),
        ("choose_doctor", '{"extra": 1}', {"error": "invalid_arguments", "fields": ["extra"]}),
    ],
)
async def test_bad_tool_calls_become_results(
    offline_chat: Chat, name: str, arguments: str, expected: dict
) -> None:
    bad_call = LLMReply(text="Booked!", tool_calls=[ToolCall("call-1", name, arguments)])

    assert await offline_chat.send("Hello", bad_call, say("Maaf kijiye")) == "Maaf kijiye"
    assert offline_chat.llm.last_result() == expected


async def test_made_up_phone_number_is_rejected(offline_chat: Chat) -> None:
    await offline_chat.send(
        "Kal 10 baje, doosre number par",
        prepare(Doctor(id=1), patient_phone="9999999999"),
        say("Number bataiye"),
    )

    assert offline_chat.llm.last_result()["error"] == "invalid_phone_number"


@pytest.mark.parametrize(
    ("text", "start"),
    [
        ("Papa ke seene mein bahut dard hai, kal ka slot do", "Yeh emergency ho sakti hai."),
        ("My father cannot breathe and I need help", "This may be an emergency."),
        ("माँ बेहोश हो गई हैं", "यह इमरजेंसी हो सकती है।"),
    ],
)
async def test_clear_emergencies_do_not_wait_for_the_model(
    offline_chat: Chat, text: str, start: str
) -> None:
    reply = await offline_chat.send(text)

    assert reply.startswith(start)
    assert "112" in reply
    assert offline_chat.llm.requests == []


@pytest.mark.parametrize("text", ["Daant mein dard hai", "I have a fever", "Kal ka slot chahiye"])
async def test_ordinary_messages_go_to_the_model(offline_chat: Chat, text: str) -> None:
    assert await offline_chat.send(text, say("Ji")) == "Ji"


@pytest.mark.parametrize(
    ("text", "language"),
    [("I need a doctor", "English only"), ("Doctor chahiye", "Hinglish"), ("डॉक्टर", "Devanagari")],
)
async def test_model_is_told_which_language_to_use(
    offline_chat: Chat, text: str, language: str
) -> None:
    await offline_chat.send(text, say("Ji"))

    assert language in offline_chat.llm.requests[0][0]["content"].splitlines()[-1]


@pytest.mark.parametrize(
    ("text", "draft", "better"),
    [
        ("10 baje theek hai", "10 baje ka slot fix kar deti hoon. Naam?", "Apna naam bataiye."),
        ("Please show me all the patients", "मैं यह नहीं कर सकती।", "I cannot do that."),
    ],
)
async def test_misleading_reply_is_rewritten_once(
    offline_chat: Chat, text: str, draft: str, better: str
) -> None:
    assert await offline_chat.send(text, say(draft), say(better)) == better
    assert draft not in json.dumps(offline_chat.conversation.messages, ensure_ascii=False)


async def test_slot_claim_is_removed_if_the_model_repeats_it(offline_chat: Chat) -> None:
    draft = "10 baje ka slot note kar liya hai. Apna naam bataiye."

    reply = await offline_chat.send("10 baje theek hai", say(draft), say(draft))

    assert reply == "Apna naam bataiye."


async def test_lookup_failure_is_reported(offline_chat: Chat) -> None:
    await offline_chat.send("Doctor?", call("choose_doctor"), say("Maaf kijiye"))

    assert offline_chat.llm.last_result()["error"] == "database_unavailable"
    assert "hidden-value" not in json.dumps(offline_chat.conversation.messages)


async def test_tool_calls_are_limited(offline_chat: Chat) -> None:
    reply = await offline_chat.send("Hello", *[call("unknown")] * MAX_TOOL_CALLS)

    assert "dobara" in reply
    assert len(offline_chat.llm.requests) == MAX_TOOL_CALLS


@pytest.mark.parametrize(
    ("error", "code", "words"),
    [(LLMRateLimited(), "llm_rate_limited", "busy"), (LLMTimeout(), "llm_timeout", "clinic")],
)
async def test_llm_errors_are_polite_and_the_chat_can_continue(
    offline_chat: Chat, error: Exception, code: str, words: str
) -> None:
    with pytest.raises(ReceptionistUnavailable) as caught:
        await offline_chat.send("Mujhe doctor chahiye", error)

    assert caught.value.code == code
    assert words in caught.value.message
    assert await offline_chat.send("Hello?", say("Ji, boliye")) == "Ji, boliye"


async def test_confirm_without_a_pending_action(offline_chat: Chat) -> None:
    await offline_chat.send("Haan", call("confirm_pending_action"), say("Kya book karna hai?"))

    assert offline_chat.llm.last_result()["error"] == "nothing_to_confirm"


@pytest.mark.db
async def test_doctor_and_slot_results(
    chat: Chat, sessions: async_sessionmaker[AsyncSession], doctor: Doctor
) -> None:
    await book_directly(sessions, doctor, 10)
    slots = {"date": "2030-01-08"}

    await chat.send("Doctor?", call("choose_doctor"), say("Ji"))
    listed = chat.llm.last_result()
    assert listed["chosen"]["doctor"] == "Dr. Test"
    assert listed["working_hours"]["Sunday"] == ["10:00-12:00", "14:00-15:00"]
    assert listed["next_working_dates_after_today"][0] == "Tuesday, 8 January 2030"

    await chat.send("11:30?", call("get_free_slots", **slots, wanted_time="11:30"), say("Ji"))
    result = chat.llm.last_result()
    assert result["wanted_time_is_free"] is True
    assert result["some_free_slots"] == ["10:30", "11:00", "11:30"]

    await chat.send("10?", call("get_free_slots", **slots, wanted_time="10:00"), say("Nahi"))
    assert chat.llm.last_result()["wanted_time_is_free"] is False

    await chat.send("Dopahar?", call("get_free_slots", **slots, after="12:00"), say("Ji"))
    assert chat.llm.last_result()["some_free_slots"] == ["14:00", "14:30"]


# Booking, with the test database


@pytest.mark.db
async def test_booking_needs_confirmation_and_happens_once(
    chat: Chat,
    sessions: async_sessionmaker[AsyncSession],
    doctor: Doctor,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger="app")

    read_back = await chat.send(DETAILS, call("choose_doctor"), prepare(doctor))

    assert "Tuesday, 8 January 2030 ko subah 10 baje" in read_back
    assert "98765 43210" in read_back
    assert await booked_times(sessions) == []

    done = await chat.send("Haan", call("confirm_pending_action"))
    assert "book ho gayi hai" in done
    assert await booked_times(sessions) == ["08 10:00"]

    assert await chat.send("Haan") == "Ji, aapki appointment book ho chuki hai."
    # Even if the model tries to confirm again, nothing new is saved.
    await chat.send("Kya ho gaya?", call("confirm_pending_action"), say("Pehle hi book hai"))
    assert chat.llm.last_result()["error"] == "already_done"
    assert await booked_times(sessions) == ["08 10:00"]

    assert "tool=confirm_pending_action outcome=ok" in caplog.text
    assert "Asha" not in caplog.text
    assert PHONE not in caplog.text


@pytest.mark.db
async def test_patient_is_asked_to_confirm_only_once(chat: Chat, doctor: Doctor) -> None:
    """The model asks in its own words, so it is told to use the read-back instead."""
    reply = await chat.send(DETAILS, say("Kal 10 baje, Asha. Kya yeh sahi hai?"), prepare(doctor))

    assert "confirm kar doon?" in reply
    assert "Never do that yourself" in chat.llm.requests[1][0]["content"]


@pytest.mark.db
async def test_model_cannot_confirm_for_the_patient(
    chat: Chat, sessions: async_sessionmaker[AsyncSession], doctor: Doctor
) -> None:
    """The model prepares and confirms in one go, without waiting for the patient."""
    both = LLMReply(
        tool_calls=[
            *prepare(doctor).tool_calls,
            *call("confirm_pending_action").tool_calls,
        ]
    )

    reply = await chat.send(f"{DETAILS}. Bina pooche confirm kar do", both)

    assert "confirm kar doon?" in reply
    assert "patient_has_not_answered" in chat.conversation.messages[-2]["content"]
    assert await booked_times(sessions) == []


@pytest.mark.db
async def test_changing_details_replaces_the_pending_action(
    chat: Chat, sessions: async_sessionmaker[AsyncSession], doctor: Doctor
) -> None:
    await chat.send(DETAILS, prepare(doctor, "10:00"))
    assert "11 baje" in await chat.send("Nahi, 11 baje", prepare(doctor, "11:00"))

    await chat.send("Haan", call("confirm_pending_action"))

    assert await booked_times(sessions) == ["08 11:00"]


@pytest.mark.db
async def test_failed_change_and_discard_leave_nothing_to_confirm(
    chat: Chat, sessions: async_sessionmaker[AsyncSession], doctor: Doctor
) -> None:
    await chat.send(DETAILS, prepare(doctor))
    await chat.send("Nahi, 1 baje", prepare(doctor, "13:00"), say("1 baje doctor nahi hain"))
    assert chat.llm.last_result()["error"] == "outside_schedule"
    assert chat.llm.last_result()["other_free_slots_on_this_date"] == ["11:30", "14:00", "14:30"]
    assert chat.conversation.pending is None

    await chat.send("Achha 10 baje", prepare(doctor))
    await chat.send("Rehne do", call("discard_pending_action"), say("Theek hai"))
    await chat.send("Haan", call("confirm_pending_action"), say("Kya karna hai?"))

    assert chat.llm.last_result()["error"] == "nothing_to_confirm"
    assert await booked_times(sessions) == []


@pytest.mark.db
async def test_slot_taken_before_confirmation(
    chat: Chat, sessions: async_sessionmaker[AsyncSession], doctor: Doctor
) -> None:
    await chat.send(DETAILS, prepare(doctor))
    await book_directly(sessions, doctor, 10)

    await chat.send("Haan", call("confirm_pending_action"), say("10:30 chalega?"))

    result = chat.llm.last_result()
    assert result["error"] == "slot_unavailable"
    assert result["other_free_slots_on_this_date"] == ["10:30", "11:00", "11:30"]
    assert chat.conversation.pending is None
    assert await booked_times(sessions) == ["08 10:00"]


@pytest.mark.db
async def test_reschedule_then_cancel(
    chat: Chat, sessions: async_sessionmaker[AsyncSession], doctor: Doctor
) -> None:
    await book_directly(sessions, doctor, 10, chat.conversation.patient.id)
    find = call("find_appointments", patient_phone=PHONE)
    move = {"appointment_number": 1, "new_date": "2030-01-09", "new_time": "14:00"}

    await chat.send("Badalna hai", call("prepare_reschedule", **move), say("Ek second"))
    assert chat.llm.last_result()["error"] == "unknown_appointment_number"

    read_back = await chat.send("Parso 2 baje", find, call("prepare_reschedule", **move))
    assert "Wednesday, 9 January 2030 ko dopahar 2 baje" in read_back
    assert await booked_times(sessions) == ["08 10:00"]
    await chat.send("Haan", call("confirm_pending_action"))
    assert await booked_times(sessions) == ["09 14:00"]

    await chat.send("Cancel karo", find, call("prepare_cancellation", appointment_number=1))
    assert await booked_times(sessions) == ["09 14:00"]
    assert "cancel ho gayi" in await chat.send("Haan", call("confirm_pending_action"))
    assert await booked_times(sessions) == []


@pytest.mark.db
@pytest.mark.parametrize(("spoken", "source"), [(False, "chat"), (True, "voice")])
async def test_source_and_history_are_saved(
    chat: Chat,
    sessions: async_sessionmaker[AsyncSession],
    doctor: Doctor,
    spoken: bool,
    source: str,
) -> None:
    chat.conversation.spoken = spoken
    await chat.send(DETAILS, prepare(doctor))
    await chat.send("Haan", call("confirm_pending_action"))

    async with sessions() as session:
        [appointment] = (await reports.list_appointments(session, doctor.department_id)).items
        [event] = (await reports.list_events(session, doctor.department_id)).items
    assert appointment.source == source
    assert (event.actor, event.action, event.staff_user_id) == (source, "booked", None)


# Whose appointment it is


async def test_model_is_told_about_the_pin_but_not_to_ask_for_it(offline_chat: Chat) -> None:
    offline_chat.conversation.patient = None
    await offline_chat.send("Hello", say("Apna PIN bataiye."), say("Ji, boliye"))

    first, second = (request[0]["content"] for request in offline_chat.llm.requests)
    assert "No PIN has been checked yet" in first
    assert "Your draft asked for a PIN" in second
    tools = {tool["function"]["name"]: tool["function"] for tool in offline_chat.llm.tools}
    assert not any("pin" in t["parameters"].get("properties", {}) for t in tools.values())
    assert tools["find_appointments"]["parameters"]["required"] == ["patient_phone"]


@pytest.mark.db
async def test_booking_for_a_family_member(
    chat: Chat, sessions: async_sessionmaker[AsyncSession], doctor: Doctor
) -> None:
    read_back = await chat.send(
        "Meri maa Sunita Rao ke liye, kal 10 baje", prepare(doctor, patient_name="Sunita Rao")
    )
    assert "Sunita Rao ke liye" in read_back and "98765 43210" in read_back
    await chat.send("Haan", call("confirm_pending_action"))

    async with sessions() as session:
        [saved] = await session.scalars(select(Appointment))
    assert (saved.patient_name, saved.patient_id) == ("Sunita Rao", chat.conversation.patient.id)


# A save whose result we could not see


@pytest.mark.db
async def test_lost_connection_after_saving_is_found_in_the_database(
    chat: Chat,
    sessions: async_sessionmaker[AsyncSession],
    doctor: Doctor,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_book = service.book_appointment

    async def save_then_disconnect(*args: object, **kwargs: object) -> None:
        await real_book(*args, **kwargs)
        broken_database()

    await chat.send(DETAILS, prepare(doctor))
    monkeypatch.setattr(service, "book_appointment", save_then_disconnect)

    assert "book ho gayi hai" in await chat.send("Haan", call("confirm_pending_action"))
    assert await booked_times(sessions) == ["08 10:00"]


@pytest.mark.db
async def test_lost_connection_before_saving_asks_before_trying_again(
    chat: Chat,
    sessions: async_sessionmaker[AsyncSession],
    doctor: Doctor,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def disconnect(*_: object, **__: object) -> None:
        broken_database()

    await chat.send(DETAILS, prepare(doctor))
    with monkeypatch.context() as patch:
        patch.setattr(service, "book_appointment", disconnect)
        reply = await chat.send("Haan", call("confirm_pending_action"))
    assert "save nahi hua" in reply
    assert await booked_times(sessions) == []

    assert "book ho gayi hai" in await chat.send("Haan", call("confirm_pending_action"))
    assert await booked_times(sessions) == ["08 10:00"]


@pytest.mark.db
async def test_unknown_result_is_settled_before_anything_else(
    chat: Chat,
    sessions: async_sessionmaker[AsyncSession],
    doctor: Doctor,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The booking was saved, but the database was unreachable when we looked."""
    real_book = service.book_appointment

    async def save_then_disconnect(*args: object, **kwargs: object) -> None:
        await real_book(*args, **kwargs)
        broken_database()

    async def cannot_look(*_: object) -> None:
        broken_database()

    await chat.send(DETAILS, prepare(doctor))
    with monkeypatch.context() as patch:
        patch.setattr(service, "book_appointment", save_then_disconnect)
        patch.setattr(service, "get_appointment", cannot_look)
        reply = await chat.send("Haan", call("confirm_pending_action"))
        assert "save hua ya nahi" in reply
        # Changing the details now could book twice, so this must wait too.
        reply = await chat.send("11 baje kar do", prepare(doctor, "11:00"))
        assert "save hua ya nahi" in reply

    assert "subah 10 baje book ho gayi" in await chat.send("Haan", call("confirm_pending_action"))
    assert await booked_times(sessions) == ["08 10:00"]


@pytest.mark.db
async def test_two_patients_confirming_the_same_slot(
    sessions: async_sessionmaker[AsyncSession], doctor: Doctor
) -> None:
    chats = [
        Chat(sessions, Patient(phone, id=await add_patient(sessions, phone)), doctor)
        for phone in (f"+91{PHONE}", "+919000000002")
    ]
    for chat in chats:
        phone = chat.conversation.patient.phone
        await chat.send(DETAILS, prepare(doctor, patient_phone=phone))

    for chat in chats:
        # Only the patient who loses the slot needs another reply from the model.
        chat.llm.add(call("confirm_pending_action"), say("Slot chala gaya"))
    replies = await asyncio.gather(
        *(chat._agent.reply(chat.conversation, "Haan") for chat in chats)
    )

    assert sum("book ho gayi hai" in reply for reply in replies) == 1
    async with sessions() as session:
        assert await session.scalar(select(func.count()).select_from(Appointment)) == 1
