"""The agent: a loop between the model and the tools.

It knows nothing about HTTP, so the voice pipeline can use it too. Handle only one message
at a time for each conversation.
"""

import asyncio
import json
import logging
import time
from collections.abc import Callable
from datetime import UTC, date, datetime

from app.agent.conversation import Conversation, Reply
from app.agent.dates import find_dates, mentioned_dates
from app.agent.language import (
    Language,
    accepts_date,
    asks_for_pin,
    asks_to_confirm,
    claims_to_hold_slot,
    clean_for_speech,
    detect_language,
    in_wrong_language,
    makes_false_promise,
    only_agrees,
    say,
    says_unavailable,
    split_sentences,
)
from app.agent.numbers import write_spoken_digits
from app.agent.pin import PLACEHOLDER, PinDesk, hide_pin, is_about_phone
from app.agent.prompt import build_system_prompt
from app.agent.safety import sounds_like_emergency
from app.agent.tools import DATABASE_ERRORS, SessionFactory, Toolbox, ToolOutcome
from app.booking.service import CLINIC_TIMEZONE
from app.llm.base import LLM, LLMError, LLMRateLimited, LLMReply, LLMTimeout, Message

logger = logging.getLogger(__name__)

MAX_TOOL_CALLS = 6  # For each patient message
MAX_HISTORY = 40  # Messages sent to the model
MAX_THINKING_SECONDS = 25


class ReceptionistUnavailable(Exception):
    """The model could not answer. `message` is polite and safe to show to the patient."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(code)
        self.code = code
        self.message = message


class Receptionist:
    def __init__(
        self,
        llm: LLM,
        open_session: SessionFactory,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        open_read_session: SessionFactory | None = None,
    ) -> None:
        self._llm = llm
        self._clock = clock
        self._toolbox = Toolbox(open_session, clock, open_read_session)
        self._pin_desk = PinDesk(open_session)

    async def warm_up(self) -> None:
        """Open the model and database connections before the patient says anything."""
        await asyncio.gather(self._llm.warm_up(), self._load_clinic())

    async def _load_clinic(self) -> None:
        try:
            await self._toolbox.load_clinic()
        except DATABASE_ERRORS:
            pass  # Already logged. The tools will try again when they are needed.

    async def finish_saves(self) -> None:
        await self._toolbox.finish_saves()

    async def reply(self, conversation: Conversation, text: str) -> str:
        """Answer one typed message, which the text evaluation uses. Every reply is seen at once."""
        reply = await self.respond(conversation, text)
        self.heard(conversation, reply)
        if reply.error:
            raise ReceptionistUnavailable(reply.error, reply.text)
        return reply.text

    async def respond(
        self, conversation: Conversation, text: str, *, typed_pin: str | None = None
    ) -> Reply:
        """Work out the answer. Call `heard` once the patient has seen or heard it.

        `typed_pin` comes from the keypad on the screen, and then there is no text.
        """
        if conversation.pin_step and typed_pin is None and is_about_phone(text):
            conversation.pin_step = None  # They are correcting the number, which the model handles.
        step = conversation.pin_step
        spoken_text = text
        # The only place where the patient's words enter the history that the model sees.
        text = write_spoken_digits(hide_pin(text, expecting=step is not None))
        if typed_pin is not None:
            text = PLACEHOLDER
        conversation.patient_messages += 1
        conversation.language = detect_language(text, conversation.language)
        if conversation.spoken and conversation.language == Language.HINGLISH:
            conversation.language = Language.HINDI  # The voice reads Devanagari much better.
        conversation.messages.append({"role": "user", "content": text})
        self._note_dates(conversation, text)
        if sounds_like_emergency(text):
            logger.info("agent outcome=emergency_advice")
            return Reply(say("emergency", conversation.language), must_hear=True)
        if step:
            reply = await self._pin_desk.take(conversation, step, spoken_text, typed_pin)
            if reply:
                return reply
            if conversation.pin_step is None and step.booking:
                return self._toolbox.read_back(conversation, step.booking).reply
        if self._repeats_confirmation(conversation, text):
            conversation.completed_at = conversation.patient_messages
            done = say(f"already_{conversation.last_completed}", conversation.language)
            return Reply(done, repeats_result=True)
        try:
            return await self._think(conversation)
        except LLMError as error:
            logger.warning("llm outcome=%s", error.code)
            sentence = "llm_busy" if isinstance(error, LLMRateLimited) else "llm_unavailable"
            return Reply(say(sentence, conversation.language), error=error.code)

    @staticmethod
    def _repeats_confirmation(conversation: Conversation, text: str) -> bool:
        """True for another "haan, confirm kar dijiye" straight after the change was saved."""
        return (
            conversation.last_completed is not None
            and conversation.pending is None
            and conversation.patient_messages == conversation.completed_at + 1
            and only_agrees(text)
        )

    def heard(
        self, conversation: Conversation, reply: Reply, spoken_part: str | None = None
    ) -> None:
        """Record what the patient really heard. Pass spoken_part if they interrupted."""
        text = reply.text if spoken_part is None else spoken_part
        if text:
            conversation.messages.append({"role": "assistant", "content": text})
        pending = conversation.pending
        if spoken_part is None and pending and reply.asks_about is pending:
            pending.read_back_at = conversation.patient_messages

        # The patient can only agree to another date after hearing all about the change.
        conversation.offered_dates = frozenset()
        if spoken_part is None and reply.offers:
            conversation.offered_dates = frozenset({reply.offers})
        elif spoken_part is None and conversation.requested_dates and says_unavailable(text):
            others = mentioned_dates(text, self._today()) - conversation.requested_dates
            conversation.offered_dates = frozenset(others)

    def _today(self) -> date:
        return self._clock().astimezone(CLINIC_TIMEZONE).date()

    def _note_dates(self, conversation: Conversation, text: str) -> None:
        """Keep the dates the patient wants, including one of ours that they agree to."""
        named = find_dates(text, self._today())
        offered, conversation.offered_dates = conversation.offered_dates, frozenset()
        if named.wanted:
            conversation.requested_dates = named.wanted
        elif named.refused:
            conversation.requested_dates -= named.refused
        elif len(offered) == 1 and accepts_date(text):
            conversation.requested_dates = offered

    async def _think(self, conversation: Conversation) -> Reply:
        """Call the model and its tools in turn until there is something to say."""
        deadline = time.monotonic() + MAX_THINKING_SECONDS
        tool_calls_left = MAX_TOOL_CALLS
        correction, corrected = "", False
        while True:
            if time.monotonic() > deadline:
                raise LLMTimeout("The whole reply took too long")
            reply = await self._ask_model(conversation, correction)
            if not reply.tool_calls:
                problem = _find_problem(clean_for_speech(reply.text), conversation)
                if not problem or corrected:
                    break
                # Ask once for a better reply. The patient never sees this one.
                logger.info("agent outcome=reply_rewritten")
                correction, corrected = f"\n{problem}", True
                continue

            # Text that comes with a tool call is dropped: it was written before the result.
            conversation.messages.append(_tool_call_message(reply))
            answer = None
            for call in reply.tool_calls:
                if tool_calls_left > 0:
                    outcome = await self._toolbox.run(conversation, call.name, call.arguments)
                else:
                    outcome = ToolOutcome({"error": "too_many_tool_calls"})
                tool_calls_left -= 1
                answer = outcome.reply or answer
                conversation.messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "content": json.dumps(outcome.result, ensure_ascii=False),
                    }
                )
            if answer:
                return answer
            if tool_calls_left <= 0:
                logger.warning("agent outcome=tool_limit_reached")
                return Reply(say("not_understood", conversation.language))
            correction = ""

        # If it still claims something untrue, keep only the other sentences.
        text = " ".join(
            part
            for part in split_sentences(clean_for_speech(reply.text))
            if not claims_to_hold_slot(part) and not makes_false_promise(part)
        )
        return Reply(text or say("not_understood", conversation.language))

    async def _ask_model(self, conversation: Conversation, extra: str = "") -> LLMReply:
        now = self._clock().astimezone(CLINIC_TIMEZONE)
        system: Message = {
            "role": "system",
            "content": build_system_prompt(conversation, now) + extra,
        }
        started = time.perf_counter()
        reply = await self._llm.complete(
            [system, *_recent_messages(conversation.messages)], self._toolbox.definitions
        )
        logger.info(
            "llm outcome=ok ms=%d input_tokens=%d output_tokens=%d",
            (time.perf_counter() - started) * 1000,
            reply.input_tokens,
            reply.output_tokens,
        )
        return reply


def _find_problem(text: str, conversation: Conversation) -> str | None:
    language = conversation.language
    if claims_to_hold_slot(text):
        return (
            "Your draft said that a slot is fixed, noted or held. That is not true before it is "
            "saved. Do not say it; only ask for the next missing detail."
        )
    if makes_false_promise(text):
        return (
            "Your draft promised something this clinic's system cannot do. It never sends an SMS, "
            "email, WhatsApp message, reminder or details, and never calls back. Leave that out."
        )
    if asks_for_pin(text) and conversation.pin_step is None:
        return (
            "Your draft asked for a PIN. Never do that yourself. The system asks for it when you "
            "call prepare_booking or find_appointments with the caller's number."
        )
    if asks_to_confirm(text) and conversation.pending is None:
        return (
            "Your draft asked the patient to confirm. Never do that yourself. If you have all "
            "the details, call the prepare tool now, because it asks. Otherwise ask for what is "
            "missing."
        )
    if text and in_wrong_language(text, language):
        return f"Your draft was in the wrong language. Write it again in {language}."
    return None


def _recent_messages(messages: list[Message]) -> list[Message]:
    """Keep recent history, starting at a patient message so tool results keep their call."""
    start = max(len(messages) - MAX_HISTORY, 0)
    while start < len(messages) and messages[start]["role"] != "user":
        start += 1
    return messages[start:]


def _tool_call_message(reply: LLMReply) -> Message:
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": call.id,
                "type": "function",
                "function": {"name": call.name, "arguments": call.arguments},
            }
            for call in reply.tool_calls
        ],
    }
