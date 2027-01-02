"""Connects our receptionist to a live call.

Speech to text -> VoiceReceptionist -> text to speech -> browser -> PlaybackTracker

This file decides when the patient has finished speaking, when to stop talking, and what the
patient really heard. Every decision about appointments stays in `app/agent`.
"""

import asyncio
import logging
import re
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from pipecat.frames.frames import (
    DataFrame,
    Frame,
    InputAudioRawFrame,
    InterimTranscriptionFrame,
    OutputAudioRawFrame,
    OutputTransportMessageUrgentFrame,
    ProposedUserStartedSpeakingFrame,
    ProposedUserStoppedSpeakingFrame,
    TranscriptionFrame,
    TTSSpeakFrame,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from app.agent import pin
from app.agent.conversation import Conversation, Reply
from app.agent.language import Language
from app.agent.receptionist import Receptionist
from app.voice.phone_number import (
    PhoneNumberCollector,
    Problem,
    asks_for_phone,
    missing_digits,
)
from app.voice.speech import fixed, for_speech, part_heard

logger = logging.getLogger(__name__)

# No Devanagari \b here either, so these look at the end of the sentence only.
_UNFINISHED = re.compile(
    r"(\b(aur|and|to|matlab|number|naam|name|is|my|mera|um+|uh+)|और|मतलब|नंबर|नम्बर|नाम|मेरा"
    r"|(नंबर|नम्बर|नाम|number) (है|hai|is))[\s,.।…]*$",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class VoiceTimings:
    """All in seconds. Tests use much shorter ones."""

    # Counted from when speech detection noticed the end, about half a second after the patient
    # really stopped. So they hear "ek second" after about 1.5 to 2 seconds.
    filler_after: float = 1.0
    phone_pause: float = 4.5  # Extra wait while a phone number or PIN is incomplete
    late_pin_words: float = 3  # Digits heard this soon after a PIN was accepted are leftovers
    unfinished_pause: float = 1.2  # Extra wait after words like "aur"
    transcript_wait: float = 1.5  # For the final words after speech stops
    # Background noise can hide the end of a sentence. Answer once the words stop changing.
    unchanged_words: float = 3
    # Sound reaches the patient's ears a little after we send it.
    playback_delay: float = 0.2
    silence_warning: float = 20
    silence_limit: float = 30
    call_limit: float = 5 * 60
    goodbye: float = 10  # Time kept for finishing the last sentence


@dataclass
class SpokenMark(DataFrame):
    """Travels behind a sentence's audio. When it comes out, the sentence has been played."""

    speech_id: int = 0


@dataclass
class Turn:
    """One thing the patient said, and when."""

    number: int
    text: str = field(repr=False)  # May contain a PIN, so it is hidden before it is shown
    started_at: float
    stopped_at: float
    final_at: float
    taken_at: float
    typed_pin: str | None = field(default=None, repr=False)  # From the keypad on the screen


@dataclass
class Speech:
    """One thing we are saying, or about to say."""

    id: int
    text: str
    speech: str
    reply: Reply | None = None  # None for a filler or a warning
    turn: Turn | None = None
    asked_at: float = 0.0
    seconds: float = 0.0  # Audio played so far
    done: asyncio.Event = field(default_factory=asyncio.Event)
    finished: bool = False


Notify = Callable[[dict[str, Any]], Awaitable[None]]


class VoiceReceptionist(FrameProcessor):
    def __init__(
        self,
        receptionist: Receptionist,
        *,
        on_end: Callable[[str], Awaitable[None]],
        timings: VoiceTimings | None = None,
        notify: Notify | None = None,
        caller_ip: str = "unknown",
    ) -> None:
        super().__init__()
        self.conversation = Conversation(language=Language.HINDI, spoken=True, caller_ip=caller_ip)
        self.spoken_characters = 0  # For working out the cost
        self._receptionist = receptionist
        self._timings = timings or VoiceTimings()
        self._on_end = on_end
        self._notify = notify or self._send_to_browser

        # What the patient is saying
        self._speaking = False
        self._words: list[str] = []
        self._partial = ""  # Words that may still change
        self._answered_partial = ""  # Words of this segment that we already answered
        self._segment_has_final = False
        self._started_at: float | None = None
        self._stopped_at = self._final_at = 0.0
        self._number = PhoneNumberCollector()
        self._pin_closed_at = -1000.0
        self._shown_pin: dict[str, Any] = {"open": False, "digits": "", "check": False}
        self._words_count = 0  # Goes up whenever the patient says something
        self._turn_timer: asyncio.Task[None] | None = None
        self._turns: asyncio.Queue[Turn] = asyncio.Queue()
        self._turn_number = 0
        self._busy = False  # Working on an answer

        # What we are saying
        self._speeches: deque[Speech] = deque()
        self._next_id = 1
        self._last_heard: Speech | None = None
        self._last_heard_at = 0.0
        self._last_question = ""  # The last thing we asked, even if it was interrupted
        self._interrupted: Speech | None = None
        self._must_repeat: Reply | None = None
        self._failures = 0

        self._tasks: list[asyncio.Task[None]] = []
        self._answering: asyncio.Task[None] | None = None
        self._active_at = time.monotonic()
        self._warned = False
        self._ending = False
        self._state = ""

    # Starting and ending

    async def begin(self) -> None:
        """Greet the patient. Call this once, when the browser is connected."""
        if self._tasks:
            return
        self._active_at = time.monotonic()
        self._answering = asyncio.create_task(self._answer_turns())
        self._tasks = [self._answering, asyncio.create_task(self._watch_limits())]
        await self._say(Reply(fixed("greeting", self.conversation.language)))

    async def cleanup(self) -> None:
        """Stop all work. A save that has started still finishes, inside the toolbox."""
        self._ending = True
        self._cancel_turn_timer()
        for task in self._tasks:
            task.cancel()
        current = asyncio.current_task()
        await asyncio.gather(*(t for t in self._tasks if t is not current), return_exceptions=True)
        await super().cleanup()

    async def _watch_limits(self) -> None:
        limits, started = self._timings, time.monotonic()
        while True:
            await asyncio.sleep(min(limits.silence_warning, limits.call_limit, 2.5) / 10)
            now = time.monotonic()
            if now - started >= limits.call_limit - limits.goodbye:
                return await self._end_call("time_limit")
            if (self._words or self._partial) and not self._turn_timer:
                # Should never happen. If it does, answer instead of staying silent.
                logger.warning("voice outcome=missing_turn_timer")
                self._end_turn_after(0, use_partial=True)
            if self._busy or self._words or (self._speeches and not self._warned):
                self._active_at = now
            silent_for = now - self._active_at
            if silent_for >= limits.silence_limit:
                return await self._end_call("silence")
            if silent_for >= limits.silence_warning and not self._warned:
                self._warned = True
                await self._say_fixed("are_you_there")

    async def _end_call(self, reason: str) -> None:
        logger.info("voice ending reason=%s", reason)
        # Give a running answer, such as the result of a save, a chance to be heard.
        until = time.monotonic() + self._timings.goodbye / 2
        while (self._busy or self._speeches) and time.monotonic() < until:
            await asyncio.sleep(0.05)
        self._ending = True
        goodbye = await self._say_fixed(f"goodbye_{reason}")
        try:
            await asyncio.wait_for(goodbye.done.wait(), self._timings.goodbye / 2)
        except TimeoutError:
            pass
        await self._on_end(reason)

    # Listening

    async def queue_frame(self, frame: Frame, *args: Any, **kwargs: Any) -> None:
        # An interruption empties the queue. The patient's own words must survive that.
        if isinstance(
            frame,
            (InterimTranscriptionFrame, TranscriptionFrame, ProposedUserStoppedSpeakingFrame),
        ):
            frame.interruptible = False
        await super().queue_frame(frame, *args, **kwargs)

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if direction == FrameDirection.UPSTREAM:
            await self.push_frame(frame, direction)
        elif isinstance(frame, ProposedUserStartedSpeakingFrame):
            self._patient_started()
        elif isinstance(frame, ProposedUserStoppedSpeakingFrame):
            self._patient_stopped()
        elif isinstance(frame, InterimTranscriptionFrame):
            await self._patient_says(frame.text, final=False)
        elif isinstance(frame, TranscriptionFrame):
            await self._patient_says(frame.text, final=True)
        elif not isinstance(frame, InputAudioRawFrame):
            await self.push_frame(frame, direction)

    def _patient_started(self) -> None:
        """Sound began. It may be only a cough, so nothing else happens until there are words."""
        self._speaking = True
        self._segment_has_final = False
        self._partial = self._answered_partial = ""
        if not self._words or self._started_at is None:
            self._started_at = time.monotonic()
        if self._words:
            # More words usually follow. But this may be only a breath or a noise that never
            # seems to end, so the timer starts again instead of stopping.
            self._end_turn_after(max(self._timings.unchanged_words, self._pause_needed()))

    def _patient_stopped(self) -> None:
        self._speaking = False
        self._stopped_at = time.monotonic()
        if self._segment_has_final:
            self._end_turn_after(self._pause_needed())
        elif self._partial:
            self._end_turn_after(
                max(self._timings.transcript_wait, self._pause_needed()),
                use_partial=not self._interrupted,
            )
        elif self._words or self._interrupted:
            self._end_turn_after(max(self._timings.transcript_wait, self._pause_needed()))

    async def _patient_says(self, text: str, *, final: bool) -> None:
        text = self._without_answered_part(text.strip())
        if not text or self._ending:
            return
        now = time.monotonic()
        self._words_count += 1
        self._active_at, self._warned = now, False
        if self._started_at is None:
            self._started_at = now
        if self._speeches:
            await self._stop_speaking()
        if not final:
            if text != self._partial:
                self._partial = text
                wait = max(self._timings.unchanged_words, self._pause_needed())
                self._end_turn_after(wait, use_partial=True)
            await self._show_state("listening")
            await self._notify(
                {"type": "patient", "final": False, "text": self._for_screen(self._so_far(text))}
            )
            return
        self._words.append(text)
        self._partial = ""
        self._segment_has_final = True
        self._final_at = now
        await self._notify(
            {"type": "patient", "final": False, "text": self._for_screen(self._so_far())}
        )
        if self._speaking:
            self._end_turn_after(max(self._timings.unchanged_words, self._pause_needed()))
        else:
            self._end_turn_after(self._pause_needed())

    def _without_answered_part(self, text: str) -> str:
        """Leave out words we answered before the speech service saw the end of the sentence."""
        answered = self._answered_partial
        if not answered:
            return text
        if text.startswith(answered):
            return text[len(answered) :].strip(" ,.।?!")
        # The final words are often only written differently, such as "10 बजे" for "दस बजे".
        return text if len(text) > len(answered) + 10 else ""

    def _so_far(self, extra: str = "") -> str:
        return " ".join([*self._words, extra]).strip()

    def _for_screen(self, text: str) -> str:
        """The transcript never shows a PIN. What we heard appears only next to the keypad."""
        step = self.conversation.pin_step
        if step is None and asks_for_phone(self._last_question):
            return text  # Part of a phone number
        expecting = step is not None or self._pin_just_closed()
        return pin.hide_pin(text, expecting=expecting and not pin.is_about_phone(text))

    def _pin_just_closed(self) -> bool:
        return time.monotonic() - self._pin_closed_at < self._timings.late_pin_words

    def _pause_needed(self) -> float:
        """Wait longer when the patient has probably not finished, as in "98765 ... 43210"."""
        text = self._so_far(self._partial)
        step = self.conversation.pin_step
        if step and not pin.is_about_phone(text):
            return self._timings.phone_pause if pin.needs_more_time(step, text) else 0
        if self._number.needs_more_time(text, asked=asks_for_phone(self._last_question)):
            return self._timings.phone_pause
        if _UNFINISHED.search(text):
            return self._timings.unfinished_pause
        return 0

    def _end_turn_after(self, seconds: float, *, use_partial: bool = False) -> None:
        self._cancel_turn_timer()
        self._turn_timer = asyncio.create_task(self._end_turn(seconds, use_partial))

    def _cancel_turn_timer(self) -> None:
        if self._turn_timer:
            self._turn_timer.cancel()
            self._turn_timer = None

    async def _end_turn(self, wait: float, use_partial: bool) -> None:
        if wait:
            await asyncio.sleep(wait)
        if use_partial and self._partial:
            logger.info("voice outcome=used_unfinished_words")
            self._words.append(self._partial)
            self._answered_partial, self._partial = self._partial, ""
            self._stopped_at = self._final_at = time.monotonic()
        self._turn_timer = None  # From here on, new speech must not cancel this task.
        text, interrupted = self._so_far(), self._interrupted
        started_at, self._started_at = self._started_at, None
        self._words, self._interrupted = [], None
        if self._pin_just_closed() and pin.hide_pin(text, expecting=True) == pin.PLACEHOLDER:
            text = ""  # Said while typing the PIN. Never take it for a phone number.
        if not text:
            # We stopped for a sound that had no words in the end, so carry on.
            if interrupted and interrupted.reply and not self._speeches and not self._busy:
                self._must_repeat = None
                await self._say(interrupted.reply)
            return
        now = time.monotonic()
        self._turn_number += 1
        turn = Turn(
            self._turn_number,
            text,
            started_at or now,
            self._stopped_at or now,
            self._final_at,
            now,
        )
        step = self.conversation.pin_step
        if step is None or pin.is_about_phone(text):
            if await self._ask_about_number(turn):
                return
        self._turns.put_nowait(turn)
        await self._notify({"type": "patient", "final": True, "text": self._for_screen(turn.text)})

    async def pin_typed(self, digits: str) -> None:
        """The patient used the keypad. This counts as a complete answer, like a spoken one."""
        if self.conversation.pin_step is None or self._ending:
            return
        now = time.monotonic()
        self._cancel_turn_timer()
        self._words, self._partial, self._interrupted = [], "", None
        self._started_at = None
        self._words_count += 1
        self.patient_is_typing()
        if self._speeches:
            await self._stop_speaking()
            self._interrupted = None
        self._turn_number += 1
        self._turns.put_nowait(Turn(self._turn_number, "", now, now, now, now, typed_pin=digits))
        await self._notify({"type": "patient", "final": True, "text": pin.PLACEHOLDER})

    def patient_is_typing(self) -> None:
        """Typing is silent, but the patient is still there."""
        self._active_at, self._warned = time.monotonic(), False

    async def _ask_about_number(self, turn: Turn) -> bool:
        """If the phone number is not complete, say so. Otherwise put the parts together."""
        asked = asks_for_phone(self._last_question)
        heard = self._number.take(turn.text, asked=asked)
        if heard.problem is None:
            turn.text = heard.text
            return False
        logger.info("voice_turn number=%d outcome=phone_%s", turn.number, heard.problem)
        await self._notify({"type": "patient", "final": True, "text": turn.text})
        while self._speeches:  # Such as the result of a save
            await self._speeches[-1].done.wait()
        await self._say(Reply(self._describe_number(heard.problem, heard.digits)), turn)
        return True

    def _describe_number(self, problem: Problem, digits: str) -> str:
        return fixed(
            f"number_{problem}",
            self.conversation.language,
            count=len(digits),
            digits=" ".join(digits),
            missing=missing_digits(digits) if digits else 0,
        )

    # Answering

    async def _answer_turns(self) -> None:
        """Answer one turn at a time. Interruptions never cancel this, so saves always finish."""
        while True:
            turn = await self._turns.get()
            self._busy = True
            try:
                await self._answer(turn)
            except Exception as error:
                # Only the type: the message could contain patient details.
                logger.error("voice_turn outcome=error type=%s", type(error).__name__)
                await self._on_end("error")
            finally:
                self._busy = False
                self._active_at = time.monotonic()
                await self._show_state()

    async def _answer(self, turn: Turn) -> None:
        # Let an earlier result finish, so the history stays in the order it was heard.
        while self._speeches:
            await self._speeches[-1].done.wait()
        await self._show_state("thinking")
        if turn.typed_pin is not None and self.conversation.pin_step is None:
            return  # Pressed twice: the first one was already accepted.
        heard = self._last_heard
        if heard and turn.started_at < self._last_heard_at + self._timings.playback_delay:
            # This answer began before the patient had heard the whole question.
            self.conversation.offered_dates = frozenset()
            if heard.reply and heard.reply.asks_about is self.conversation.pending:
                if self.conversation.pending:
                    self.conversation.pending.read_back_at = None
        words_before = self._words_count
        filler = asyncio.create_task(self._fill_silence(turn, words_before))
        try:
            reply = await self._receptionist.respond(
                self.conversation, turn.text, typed_pin=turn.typed_pin
            )
        finally:
            filler.cancel()
            await self._announce_bookings()
            await self._show_pin()

        if self._ending and not reply.must_hear:
            return
        patient_went_on = self._words_count != words_before
        if patient_went_on and not reply.must_hear:
            logger.info("voice_turn number=%d outcome=patient_continued", turn.number)
            return
        while patient_went_on and self._speaking:
            await asyncio.sleep(0.05)  # Do not talk over them, but do tell them.

        repeat, self._must_repeat = self._must_repeat, None
        if repeat and not reply.must_hear:
            first = await self._say(repeat, turn)
            await first.done.wait()
            if not first.finished or reply.repeats_result:
                return
        await self._say(reply, turn)

    async def _fill_silence(self, turn: Turn, words_before: int) -> None:
        since_stopped = time.monotonic() - turn.stopped_at
        await asyncio.sleep(max(self._timings.filler_after - since_stopped, 0))
        if self._words_count == words_before and not self._ending:
            await self._say_fixed("filler", turn)

    # Speaking

    async def _say_fixed(self, sentence: str, turn: Turn | None = None) -> Speech:
        text = fixed(sentence, self.conversation.language)
        return await self._start_speech(Speech(self._new_id(), text, text, turn=turn))

    async def _say(self, reply: Reply, turn: Turn | None = None) -> Speech:
        speech = for_speech(reply.text, self.conversation.language)
        return await self._start_speech(Speech(self._new_id(), reply.text, speech, reply, turn))

    def _new_id(self) -> int:
        self._next_id += 1
        return self._next_id

    async def _start_speech(self, speech: Speech) -> Speech:
        speech.asked_at = time.monotonic()
        if speech.reply:
            # A read-back contains the phone number, but does not ask for one.
            self._last_question = "" if speech.reply.asks_about else speech.text
        self.spoken_characters += len(speech.speech)
        self._speeches.append(speech)
        await self.push_frame(TTSSpeakFrame(speech.speech, append_to_context=False))
        await self.push_frame(SpokenMark(speech_id=speech.id))
        return speech

    async def audio_played(self, seconds: float) -> None:
        """Called by the PlaybackTracker for every piece of audio sent to the browser."""
        if not self._speeches:
            return
        speech = self._speeches[0]
        if speech.seconds == 0:
            await self._show_state("speaking")
            await self._notify({"type": "receptionist", "id": speech.id, "text": speech.text})
            self._log_first_sound(speech)
        speech.seconds += seconds

    async def finished(self, speech_id: int) -> None:
        """Called by the PlaybackTracker when all audio of a sentence has been sent."""
        if not self._speeches or self._speeches[0].id != speech_id:
            return  # It was interrupted just before the end.
        speech = self._speeches.popleft()
        # No one speaks 40 characters a second, so with less audio something went wrong.
        speech.finished = speech.seconds >= len(speech.speech) / 40
        if not speech.finished:
            logger.warning("voice speech=%d outcome=no_audio", speech.id)
            self._failures += 1
            if speech.reply:
                self._receptionist.heard(self.conversation, speech.reply, "")
                if speech.reply.must_hear:
                    self._must_repeat = speech.reply
        else:
            self._failures = 0
            if speech.reply:
                self._receptionist.heard(self.conversation, speech.reply)
                self._last_heard, self._last_heard_at = speech, time.monotonic()
        speech.done.set()
        if self._failures >= 2:
            await self._on_end("speech_unavailable")
        await self._show_state()

    async def _stop_speaking(self) -> None:
        """The patient interrupted. Remember only the part that they heard."""
        speeches, self._speeches = list(self._speeches), deque()
        for speech in speeches:
            if speech.reply:
                part = part_heard(speech.text, speech.speech, speech.seconds)
                self._receptionist.heard(self.conversation, speech.reply, part)
                self._interrupted = speech
                if speech.reply.must_hear:
                    self._must_repeat = speech.reply
                await self._notify({"type": "interrupted", "id": speech.id, "text": part})
            speech.done.set()
        logger.info("voice outcome=interrupted")
        await self.broadcast_interruption()

    # Telling the browser

    async def _announce_bookings(self) -> None:
        """Tell the page about bookings that are really saved, once each."""
        saved = self.conversation.new_bookings
        while saved:
            booking = saved.pop(0)
            await self._notify(
                {
                    "type": "booked",
                    "id": str(booking.id),
                    "doctor": booking.doctor_name,
                    "department": booking.department,
                    "hospital": booking.hospital,
                    "start_time": booking.start_time.isoformat(),
                }
            )

    async def _show_pin(self) -> None:
        """Open or close the keypad, and show the digits we heard so the patient can check them."""
        step = self.conversation.pin_step
        shown = {
            "open": step is not None,
            "digits": step.digits if step else "",
            "check": step is not None and step.checking,
        }
        if self._shown_pin["open"] and step is None:
            self._pin_closed_at = time.monotonic()
        if shown != self._shown_pin:
            self._shown_pin = shown
            await self._notify({"type": "pin", **shown})

    async def _show_state(self, state: str | None = None) -> None:
        if state is None:
            state = "speaking" if self._speeches else "thinking" if self._busy else "listening"
        if state != self._state:
            self._state = state
            await self._notify({"type": "state", "state": state})

    async def _send_to_browser(self, message: dict[str, Any]) -> None:
        await self.push_frame(OutputTransportMessageUrgentFrame(message=message))

    def _log_first_sound(self, speech: Speech) -> None:
        turn = speech.turn
        if turn is None:
            return
        now = time.monotonic()
        logger.info(
            "voice_turn number=%d kind=%s stt_ms=%d pause_ms=%d agent_ms=%d tts_ms=%d",
            turn.number,
            "reply" if speech.reply else "filler",
            max(turn.final_at - turn.stopped_at, 0) * 1000,
            (turn.taken_at - max(turn.final_at, turn.stopped_at)) * 1000,
            (speech.asked_at - turn.taken_at) * 1000,
            (now - speech.asked_at) * 1000,
        )

    def log_browser_delay(self, milliseconds: int) -> None:
        """What the browser measured: from the patient's last sound to our first sound."""
        logger.info("voice_turn number=%d browser_ms=%d", self._turn_number, milliseconds)


class PlaybackTracker(FrameProcessor):
    """Sits after the browser output, so it sees audio only when it has been sent."""

    def __init__(self, receptionist: VoiceReceptionist) -> None:
        super().__init__()
        self._receptionist = receptionist

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, OutputAudioRawFrame):
            await self._receptionist.audio_played(len(frame.audio) / 2 / frame.sample_rate)
        elif isinstance(frame, SpokenMark):
            await self._receptionist.finished(frame.speech_id)
        else:
            await self.push_frame(frame, direction)
