"""The small interface between the agent and any LLM provider.

Messages and tools use the common chat-completions format. To change provider, write
another class with the same `complete` method.
"""

from dataclasses import dataclass, field
from typing import Any, Protocol

Message = dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str  # JSON text written by the model. Always validate it.


@dataclass(frozen=True)
class LLMReply:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0


class LLM(Protocol):
    async def complete(self, messages: list[Message], tools: list[dict[str, Any]]) -> LLMReply: ...

    async def warm_up(self) -> None:
        """Connect early, so the first reply does not wait for it. Must not cost anything."""


class LLMError(Exception):
    """The LLM could not answer. Never includes the key, the request or the response."""

    code = "llm_unavailable"


class LLMTimeout(LLMError):
    code = "llm_timeout"


class LLMRateLimited(LLMError):
    code = "llm_rate_limited"


class LLMOutOfCredits(LLMError):
    code = "llm_out_of_credits"
