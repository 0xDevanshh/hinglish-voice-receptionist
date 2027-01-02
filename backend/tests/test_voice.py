"""Live calls with fake speech services: no internet, no cost, and time runs 50 times faster.

The turn handling, the agent and its confirmation rules are real.
"""

import asyncio
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from types import SimpleNamespace
from typing import Any

import pytest
from pipecat.frames.frames import (
    Frame,
    InterimTranscriptionFrame,
    OutputAudioRawFrame,
    ProposedUserStartedSpeakingFrame,
    ProposedUserStoppedSpeakingFrame,
    TranscriptionFrame,
    TTSSpeakFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineWorker
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.workers.runner import WorkerRunner
from sqlalchemy.exc import OperationalError

from app.agent.receptionist import Receptionist
from app.booking import service
from app.booking.errors import SlotUnavailable
from app.booking.service import CLINIC_TIMEZONE
from app.models import Doctor
from app.voice.receptionist import PlaybackTracker, VoiceReceptionist, VoiceTimings
from app.voice.speech import SPEECH_CHARACTERS_PER_SECOND
from tests.fake_clinic import PATIENT
from tests.fake_llm import FakeLLM, call, say

pytestmark = pytest.mark.anyio

NOW = datetime(2030, 1, 7, 8, 0, tzinfo=CLINIC_TIMEZONE)
PHONE = "9876543210"
SPEED = 50
TIMINGS = VoiceTimings(
    filler_after=0.15,
    phone_pause=0.5,
    late_pin_words=1,
    unfinished_pause=0.1,
    transcript_wait=0.1,
    unchanged_words=0.3,
    playback_delay=0.005,
    silence_warning=60,
    silence_limit=90,
    call_limit=120,
    goodbye=1,
)


class FakeSpeaker(FrameProcessor):
    """Stands in for text to speech and the browser: plays sound slowly enough to interrupt."""

    def __init__(self) -> None:
        super().__init__()
        self.started: list[str] = []
        self.broken = False

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if not isinstance(frame, TTSSpeakFrame):
            await self.push_frame(frame, direction)
            return
        self.started.append(frame.text)
        if self.broken:
            return
        for _ in range(10):
            seconds = len(frame.text) / SPEECH_CHARACTERS_PER_SECOND / 10
            audio = bytes(2 * int(8000 * seconds))
            await self.push_frame(OutputAudioRawFrame(audio, 8000, 1))
            await asyncio.sleep(seconds / SPEED)


class Phone:
    """A patient on a call."""

    def __init__(self, timings: VoiceTimings) -> None:
        self.llm = FakeLLM()
        self.messages: list[dict[str, Any]] = []
        self.ended: list[str] = []
        self.agent = Receptionist(self.llm, no_database, clock=lambda: NOW)
        self.voice = VoiceReceptionist(
            self.agent, on_end=self._end, timings=timings, notify=self._notify
        )
        self.voice.conversation.patient = PATIENT  # Most tests start after the PIN
        self.speaker = FakeSpeaker()
        self.worker = PipelineWorker(
            Pipeline([self.voice, self.speaker, PlaybackTracker(self.voice)]),
            enable_rtvi=False,
            idle_timeout_secs=None,
        )

    async def _end(self, reason: str) -> None:
        self.ended.append(reason)

    async def _notify(self, message: dict[str, Any]) -> None:
        self.messages.append(message)

    @property
    def conversation(self):
        return self.voice.conversation

    @property
    def history(self) -> list[tuple[str, str]]:
        return [(m["role"], m["content"]) for m in self.conversation.messages if m["content"]]

    async def start_speaking(self) -> None:
        await self.worker.queue_frame(ProposedUserStartedSpeakingFrame())

    async def partial(self, text: str) -> None:
        await self.worker.queue_frame(InterimTranscriptionFrame(text, "", ""))

    async def stop_speaking(self, text: str = "") -> None:
        await self.worker.queue_frame(ProposedUserStoppedSpeakingFrame())
        if text:
            await self.worker.queue_frame(TranscriptionFrame(text, "", "", finalized=True))

    async def says(self, text: str, *steps: object) -> None:
        self.llm.add(*steps)
        await self.start_speaking()
        await self.partial(text.split()[0])
        await self.stop_speaking(text)

    async def until(self, condition: Callable[[], object], timeout: float = 5) -> None:
        async with asyncio.timeout(timeout):
            while not condition():
                await asyncio.sleep(0.005)

    async def quiet(self) -> None:
        """Wait until everything was answered and played."""
        await asyncio.sleep(0.03)
        await self.until(
            lambda: (
                not self.voice._speeches
                and not self.voice._busy
                and not self.voice._words
                and not self.voice._turn_timer
            )
        )
        await asyncio.sleep(0.02)

    async def ask(self, text: str, *steps: object) -> str:
        """Say something, and wait for the whole answer. Returns the last sentence spoken."""
        before = len(self.speaker.started)
        await self.says(text, *steps)
        await self.until(lambda: len(self.speaker.started) > before)
        await self.quiet()
        return self.speaker.started[-1]

    async def until_playing(self, words: str) -> None:
        await self.until(
            lambda: (
                self.voice._speeches
                and words in self.voice._speeches[0].text
                and self.voice._speeches[0].seconds > 0
            )
        )


def no_database() -> Any:
    @asynccontextmanager
    async def session() -> AsyncIterator[None]:
        yield None

    return session()


@asynccontextmanager
async def phone_call(timings: VoiceTimings = TIMINGS) -> AsyncIterator[Phone]:
    phone = Phone(timings)
    started = asyncio.Event()

    @phone.worker.event_handler("on_pipeline_started")
    async def on_started(*_: object) -> None:
        started.set()

    runner = WorkerRunner(handle_sigint=False)
    await runner.add_workers(phone.worker)
    running = asyncio.create_task(runner.run())
    try:
        async with asyncio.timeout(5):
            await started.wait()
        await phone.voice.begin()
        yield phone
    finally:
        await phone.worker.cancel()
        async with asyncio.timeout(5):
            await running


@pytest.fixture
async def phone(clinic: SimpleNamespace) -> AsyncIterator[Phone]:
    async with phone_call() as phone:
        await phone.quiet()
        yield phone


@pytest.fixture
def clinic(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """The booking service without a database. Saving waits while `may_save` is not set."""
    state = SimpleNamespace(saved=[], saving=asyncio.Event(), may_save=asyncio.Event())
    state.may_save.set()

    async def check_slot(_: Any, doctor_id: int, start_time: datetime, *, now: datetime):
        return Doctor(id=doctor_id, name="Dr. Asha Verma (Demo)"), start_time

    async def book(_: Any, **details: Any) -> Any:
        state.saving.set()
        await state.may_save.wait()
        state.saved.append(details["start_time"])
        return SimpleNamespace(patient_id=1)

    monkeypatch.setattr(service, "check_slot", check_slot)
    monkeypatch.setattr(service, "book_appointment", book)
    return state


def prepare(time: str = "10:00") -> Any:
    return call(
        "prepare_booking",
        doctor_id=1,
        date="2030-01-08",
        time=time,
        patient_name="पूजा",
        patient_phone=PHONE,
    )


CONFIRM = "confirm_pending_action"
QUESTION = "क्या मैं इसे"  # The end of the read-back


async def test_greeting_then_answer(phone: Phone) -> None:
    assert phone.speaker.started[0].startswith("नमस्ते! मैं clinic की AI assistant हूँ")

    assert await phone.ask("मुझे appointment चाहिए", say("किस doctor से?")) == "किस doctor से?"

    assert phone.history[-2:] == [
        ("user", "मुझे appointment चाहिए"),
        ("assistant", "किस doctor से?"),
    ]
    states = [m["state"] for m in phone.messages if m["type"] == "state"]
    assert states[-4:] == ["listening", "thinking", "speaking", "listening"]


async def test_booking_by_voice(phone: Phone, clinic: SimpleNamespace) -> None:
    spoken = await phone.ask(f"मैं पूजा, number {PHONE}", prepare())

    assert "nine eight seven, six five four, three two one zero" in spoken
    assert "मंगलवार, 8 जनवरी को सुबह दस बजे" in spoken
    assert "(Demo)" not in spoken
    shown = [m["text"] for m in phone.messages if m["type"] == "receptionist"][-1]
    assert "98765 43210" in shown  # The screen keeps the normal written form
    assert clinic.saved == []

    assert "बुक हो गई" in await phone.ask("हाँ जी", call(CONFIRM))
    assert len(clinic.saved) == 1

    await phone.ask("हाँ", call(CONFIRM), say("पहले ही book है"))
    assert len(clinic.saved) == 1


@pytest.mark.parametrize("answer", ["हाँ", "haan", "yes"])
async def test_interrupted_read_back_cannot_be_confirmed(
    phone: Phone, clinic: SimpleNamespace, answer: str
) -> None:
    await phone.says(f"मैं पूजा, number {PHONE}", prepare())
    await phone.until_playing(QUESTION)

    # "Haan" while the details are still being read: nothing saved, and they are read again.
    spoken = await phone.ask(answer, call(CONFIRM))

    assert clinic.saved == []
    assert "nine eight seven" in spoken
    assert [text for text in phone.speaker.started if "nine eight seven" in text] == [spoken] * 2
    assert not any(QUESTION in text for role, text in phone.history[:-1] if role == "assistant")

    await phone.ask(answer, call(CONFIRM))
    assert len(clinic.saved) == 1


async def test_answer_that_began_during_the_read_back_does_not_count(
    phone: Phone, clinic: SimpleNamespace
) -> None:
    """The patient starts just before the end, and the words arrive just after it."""
    await phone.says(f"मैं पूजा, number {PHONE}", prepare())
    await phone.until_playing(QUESTION)
    await phone.start_speaking()
    await phone.until(lambda: not phone.voice._speeches)
    phone.llm.add(call(CONFIRM))
    await phone.stop_speaking("हाँ")
    await phone.quiet()

    assert clinic.saved == []
    assert "nine eight seven" in phone.speaker.started[-1]


async def test_no_audio_means_the_details_were_not_heard(
    phone: Phone, clinic: SimpleNamespace
) -> None:
    phone.speaker.broken = True
    await phone.ask(f"मैं पूजा, number {PHONE}", prepare())
    phone.speaker.broken = False

    await phone.ask("हाँ", call(CONFIRM))

    assert clinic.saved == []


async def test_a_clear_no_is_never_saved(phone: Phone, clinic: SimpleNamespace) -> None:
    await phone.ask(f"मैं पूजा, number {PHONE}", prepare())

    await phone.ask("नहीं, रुकिए", call(CONFIRM), say("क्या बदलना है?"))

    assert clinic.saved == []
    assert phone.llm.last_result()["error"] == "patient_did_not_agree"


async def test_interruption_during_a_save_still_tells_the_result(
    phone: Phone, clinic: SimpleNamespace
) -> None:
    clinic.may_save.clear()
    await phone.ask(f"मैं पूजा, number {PHONE}", prepare())
    await phone.says("हाँ", call(CONFIRM))
    await phone.until(clinic.saving.is_set)

    await phone.says("एक और बात थी", say("जी, बताइए"))
    await asyncio.sleep(0.05)
    assert clinic.saved == []
    clinic.may_save.set()
    await phone.quiet()

    assert len(clinic.saved) == 1
    assert "बुक हो गई" in phone.speaker.started[-2]
    assert phone.speaker.started[-1] == "जी, बताइए"


def booked_messages(phone: Phone) -> list[dict[str, Any]]:
    return [m for m in phone.messages if m["type"] == "booked"]


async def test_page_is_told_once_and_only_after_the_save(
    phone: Phone, clinic: SimpleNamespace
) -> None:
    # Only saying that it is booked is not enough.
    await phone.ask("बुक हो गई क्या?", say("जी, appointment बुक हो गई है।"))
    await phone.ask(f"मैं पूजा, number {PHONE}", prepare())
    clinic.may_save.clear()
    await phone.says("हाँ", call(CONFIRM))
    await phone.until(clinic.saving.is_set)
    await asyncio.sleep(0.05)
    assert booked_messages(phone) == []

    clinic.may_save.set()
    await phone.until(lambda: booked_messages(phone))
    await phone.quiet()
    await phone.ask("हाँ, confirm कर दीजिए")

    [message] = booked_messages(phone)
    assert message["doctor"] == "Dr. Asha Verma"
    assert message["start_time"] == "2030-01-08T10:00:00+05:30"
    assert set(message) == {"type", "id", "doctor", "start_time"}  # No name or phone number


@pytest.mark.parametrize("problem", [SlotUnavailable(), OperationalError("x", {}, Exception())])
async def test_page_is_not_told_when_the_save_fails(
    phone: Phone, clinic: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, problem: Exception
) -> None:
    async def fail(*_: Any, **__: Any) -> None:
        raise problem

    async def nothing(*_: Any, **__: Any) -> Any:
        return None

    monkeypatch.setattr(service, "book_appointment", fail)
    monkeypatch.setattr(service, "get_appointment", nothing)
    monkeypatch.setattr(service, "get_free_slots", nothing)
    await phone.ask(f"मैं पूजा, number {PHONE}", prepare())
    await phone.says("हाँ", call(CONFIRM), say("वह slot अभी चला गया।"))
    await phone.quiet()

    assert booked_messages(phone) == []


async def test_interrupted_result_is_said_again(phone: Phone, clinic: SimpleNamespace) -> None:
    await phone.ask(f"मैं पूजा, number {PHONE}", prepare())
    await phone.says("हाँ", call(CONFIRM))
    await phone.until_playing("बुक हो गई")

    await phone.ask("हेलो?", say("जी, बताइए"))

    assert ["बुक हो गई" in text for text in phone.speaker.started[-3:]] == [True, True, False]
    assert len(clinic.saved) == 1


async def test_hanging_up_during_a_save_lets_it_finish(clinic: SimpleNamespace) -> None:
    clinic.may_save.clear()
    async with phone_call() as phone:
        await phone.quiet()
        await phone.ask(f"मैं पूजा, number {PHONE}", prepare())
        await phone.says("हाँ", call(CONFIRM))
        await phone.until(clinic.saving.is_set)

    assert clinic.saved == []
    clinic.may_save.set()
    await phone.agent.finish_saves()
    assert len(clinic.saved) == 1


async def test_history_has_only_what_was_heard(phone: Phone) -> None:
    long_answer = " ".join(f"word{number}" for number in range(40))
    await phone.says("बताइए", say(long_answer))
    await phone.until_playing("word0")
    await asyncio.sleep(0.05)

    await phone.ask("रुकिए, dentist चाहिए", say("ठीक है"))

    heard = phone.history[-3][1]
    assert heard.startswith("word0 ") and heard.endswith("…")
    assert "word39" not in heard
    assert phone.messages[-1]["type"] == "state"


async def test_cough_is_ignored(phone: Phone) -> None:
    long_answer = " ".join(["शब्द"] * 30)
    await phone.says("बताइए", say(long_answer))
    await phone.until_playing("शब्द")
    await phone.start_speaking()
    await phone.stop_speaking()
    await phone.quiet()

    assert phone.history[-1] == ("assistant", long_answer)
    assert phone.conversation.patient_messages == 1


async def test_noise_mistaken_for_words_repeats_the_sentence(phone: Phone) -> None:
    await phone.says("बताइए", say("किस doctor से मिलना चाहेंगे आप, बताइए?"))
    await phone.until_playing("किस doctor")
    await phone.start_speaking()
    await phone.partial("ह")
    await phone.stop_speaking()
    await phone.quiet()

    assert phone.speaker.started[-1] == phone.speaker.started[-2]
    assert phone.conversation.patient_messages == 1


async def test_background_noise_cannot_hide_the_end_of_a_sentence(phone: Phone) -> None:
    phone.llm.add(say("किस समय?"))
    await phone.start_speaking()
    await phone.partial("कल")
    await phone.partial("कल दस बजे")
    await phone.until(lambda: phone.speaker.started[-1] == "किस समय?")
    await phone.stop_speaking("कल 10 बजे।")  # The late final words are not a second message
    await phone.quiet()

    assert phone.conversation.patient_messages == 1
    assert ("user", "कल दस बजे") in phone.history


# Phone numbers. Here 0.1 seconds stand for 1 second, and the longest allowed pause is 5.


async def hear(phone: Phone, text: str) -> None:
    await phone.start_speaking()
    await phone.partial(text)
    await phone.stop_speaking(text)


async def ask_for_number(phone: Phone) -> None:
    await phone.ask("बुक करना है", say("अपना phone number बताइए"))
    phone.llm.add(say("धन्यवाद"))


@pytest.mark.parametrize("pause", [0.1, 0.2, 0.4])
@pytest.mark.parametrize(
    "parts",
    [
        ["98765", "43210"],
        ["987", "654", "3210"],
        ["नौ आठ सात", "छह पाँच चार", "तीन दो एक शून्य"],
        ["मेरा नंबर 98 double", "seven 65", "4321"],
    ],
)
async def test_phone_number_with_pauses_is_one_message(
    phone: Phone, parts: list[str], pause: float
) -> None:
    await ask_for_number(phone)
    spoken_before = len(phone.speaker.started)
    for part in parts[:-1]:
        await hear(phone, part)
        await asyncio.sleep(pause)
    assert len(phone.speaker.started) == spoken_before  # Still waiting, without a word
    await hear(phone, parts[-1])
    await phone.quiet()

    assert phone.speaker.started[spoken_before:] == ["धन्यवाद"]
    number = "9877654321" if "double" in parts[0] else PHONE
    assert phone.history[-2][0] == "user" and phone.history[-2][1].endswith(number)


@pytest.mark.parametrize("breath_ends", [True, False])
async def test_breath_inside_a_phone_number(phone: Phone, breath_ends: bool) -> None:
    """This got stuck: a sound without words stopped the timer, and nothing started it again."""
    await ask_for_number(phone)
    await hear(phone, "98765")
    await asyncio.sleep(0.05)
    await phone.start_speaking()
    if breath_ends:
        await phone.stop_speaking()
    await asyncio.sleep(0.2)
    await hear(phone, "43210")
    await phone.quiet()

    assert phone.history[-2] == ("user", PHONE)
    assert phone.speaker.started[-1] == "धन्यवाद"


@pytest.mark.parametrize("noise", [True, False])
async def test_silence_in_a_phone_number_asks_for_the_rest(phone: Phone, noise: bool) -> None:
    await ask_for_number(phone)
    await hear(phone, "98765")
    if noise:
        await phone.start_speaking()  # And it never stops
    await phone.until(lambda: "digits" in phone.speaker.started[-1])
    await phone.quiet()
    assert "5 digits सुने: nine eight seven six five" in phone.speaker.started[-1]
    assert "बाकी 5 digits" in phone.speaker.started[-1]
    assert len(phone.llm.requests) == 1  # The model is not involved

    await hear(phone, "43210")
    await phone.quiet()

    assert phone.history[-2] == ("user", PHONE)


async def test_phone_number_can_be_corrected(phone: Phone) -> None:
    await ask_for_number(phone)
    await hear(phone, "98764")
    await asyncio.sleep(0.1)
    await hear(phone, "नहीं नहीं, 98765")
    await asyncio.sleep(0.1)
    await hear(phone, "43210")
    await phone.quiet()

    assert phone.history[-2] == ("user", PHONE)


async def test_phone_number_can_be_started_again(phone: Phone) -> None:
    await ask_for_number(phone)
    await hear(phone, "98764")
    await phone.until(lambda: "digits" in phone.speaker.started[-1])
    await hear(phone, "गलत है, फिर से बताता हूँ")
    await phone.until(lambda: "शुरू से" in phone.speaker.started[-1])
    await phone.quiet()
    await hear(phone, PHONE)
    await phone.quiet()

    assert phone.history[-2] == ("user", PHONE)


async def test_complete_number_is_answered_without_waiting(phone: Phone) -> None:
    await ask_for_number(phone)
    await hear(phone, PHONE)
    await asyncio.sleep(0.15)

    assert phone.speaker.started[-1] == "धन्यवाद"


async def test_words_are_never_held_forever(phone: Phone) -> None:
    """Any order of sounds and words must end in an answer."""
    phone.llm.add(say("जी"))
    await phone.start_speaking()
    await phone.worker.queue_frame(TranscriptionFrame("कल आना है", "", "", finalized=True))
    await phone.until(lambda: phone.speaker.started[-1] == "जी")


async def test_patient_continues_while_we_think(phone: Phone) -> None:
    await phone.start_speaking()
    await phone.stop_speaking("मुझे कल आना है")
    phone.llm.add(say("किस doctor से?"), say("Dentist, ठीक है"))
    await phone.until(lambda: phone.voice._busy or phone.speaker.started[-1] == "किस doctor से?")
    await phone.says("dentist के पास")
    await phone.quiet()

    assert phone.speaker.started[-1] == "Dentist, ठीक है"
    if "किस doctor से?" not in phone.speaker.started:
        assert ("assistant", "किस doctor से?") not in phone.history


async def test_filler_only_for_slow_replies(phone: Phone, clinic: SimpleNamespace) -> None:
    clinic.may_save.clear()
    await phone.ask(f"मैं पूजा, number {PHONE}", prepare())
    assert not any("check करती" in text for text in phone.speaker.started)

    await phone.says("हाँ", call(CONFIRM))
    await phone.until(lambda: "check करती" in phone.speaker.started[-1])
    clinic.may_save.set()
    await phone.quiet()

    assert sum("check करती" in text for text in phone.speaker.started) == 1
    assert "बुक हो गई" in phone.speaker.started[-1]


async def test_emergency_in_devanagari_needs_no_model(phone: Phone) -> None:
    assert "one one two" in await phone.ask("पापा के सीने में बहुत pain हो रहा है")
    assert phone.llm.requests == []


async def test_english_patient_gets_english(phone: Phone) -> None:
    await phone.ask("I want to see a doctor", say("Sure"))

    assert "English only" in phone.llm.requests[0][0]["content"].splitlines()[-1]


async def test_silence_warns_and_then_ends_the_call(clinic: SimpleNamespace) -> None:
    timings = VoiceTimings(silence_warning=0.3, silence_limit=0.6, goodbye=1)
    async with phone_call(timings) as phone:
        await phone.until(lambda: phone.ended)

    assert "line पर हैं" in phone.speaker.started[1]
    assert "बंद कर रही" in phone.speaker.started[2]
    assert phone.ended == ["silence"]


async def test_call_ends_at_the_time_limit(clinic: SimpleNamespace) -> None:
    async with phone_call(VoiceTimings(call_limit=1.3, goodbye=1)) as phone:
        await phone.until(lambda: phone.ended)

    assert phone.ended == ["time_limit"]


async def test_call_ends_when_speech_stops_working(phone: Phone) -> None:
    phone.speaker.broken = True
    await phone.ask("हेलो", say("जी"))
    await phone.ask("हेलो", say("जी"))

    assert phone.ended == ["speech_unavailable"]


async def test_nothing_private_is_logged(phone: Phone, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    await phone.ask(f"मैं पूजा, number {PHONE}", prepare())
    await phone.ask("हाँ", call(CONFIRM))

    assert "voice_turn number=1 kind=reply" in caplog.text
    for private in ["पूजा", "Asha", PHONE, "nine eight", "98765"]:
        assert private not in caplog.text
