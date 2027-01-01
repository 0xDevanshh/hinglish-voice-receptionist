"""The agent: a loop between the model and the tools.

It knows nothing about HTTP, so the voice pipeline can use it too. Handle only one message
at a time for each conversation.
"""

import json
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime

from app.agent.conversation import Conversation
from app.agent.language import clean_for_speech, detect_language, say
from app.agent.prompt import build_system_prompt
from app.agent.safety import sounds_like_emergency
from app.agent.tools import SessionFactory, Toolbox, ToolOutcome
from app.booking.service import CLINIC_TIMEZONE
from app.llm.base import LLM, LLMError, LLMRateLimited, LLMReply, LLMTimeout, Message

logger = logging.getLogger(__name__)

MAX_TOOL_CALLS = 6  # For each patient message
MAX_HISTORY = 40  # Messages sent to the model
MAX_THINKING_SECONDS = 60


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
    ) -> None:
        self._llm = llm
        self._clock = clock
        self._toolbox = Toolbox(open_session, clock)

    async def reply(self, conversation: Conversation, text: str) -> str:
        """Answer one patient message."""
        conversation.patient_messages += 1
        conversation.language = detect_language(text, conversation.language)
        conversation.messages.append({"role": "user", "content": text})
        if sounds_like_emergency(text):
            logger.info("agent outcome=emergency_advice")
            answer = say("emergency", conversation.language)
            conversation.messages.append({"role": "assistant", "content": answer})
            return answer
        try:
            answer = await self._think(conversation)
        except LLMError as error:
            logger.warning("llm outcome=%s", error.code)
            sentence = "llm_busy" if isinstance(error, LLMRateLimited) else "llm_unavailable"
            answer = say(sentence, conversation.language)
            conversation.messages.append({"role": "assistant", "content": answer})
            raise ReceptionistUnavailable(error.code, answer) from None
        conversation.messages.append({"role": "assistant", "content": answer})
        return answer

    async def _think(self, conversation: Conversation) -> str:
        """Call the model and its tools in turn until there is something to say."""
        deadline = time.monotonic() + MAX_THINKING_SECONDS
        tool_calls_left = MAX_TOOL_CALLS
        while True:
            if time.monotonic() > deadline:
                raise LLMTimeout("The whole reply took too long")
            reply = await self._ask_model(conversation)
            if not reply.tool_calls:
                break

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
                return say("not_understood", conversation.language)
        return clean_for_speech(reply.text) or say("not_understood", conversation.language)

    async def _ask_model(self, conversation: Conversation) -> LLMReply:
        now = self._clock().astimezone(CLINIC_TIMEZONE)
        system: Message = {"role": "system", "content": build_system_prompt(conversation, now)}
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
