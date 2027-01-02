"""A scripted model for tests. It never uses the internet."""

import json
from collections.abc import Callable
from copy import deepcopy
from typing import Any

from app.llm.base import LLMReply, Message, ToolCall

Step = LLMReply | Exception | Callable[[list[Message]], LLMReply]


def call(name: str, **arguments: Any) -> LLMReply:
    return LLMReply(tool_calls=[ToolCall(f"call-{name}", name, json.dumps(arguments))])


def say(text: str) -> LLMReply:
    return LLMReply(text=text)


class FakeLLM:
    def __init__(self, *steps: Step) -> None:
        self.steps = list(steps)
        self.requests: list[list[Message]] = []
        self.tools: list[dict[str, Any]] = []

    def add(self, *steps: Step) -> None:
        self.steps.extend(steps)

    async def complete(self, messages: list[Message], tools: list[dict[str, Any]]) -> LLMReply:
        self.requests.append(deepcopy(messages))
        self.tools = tools
        assert self.steps, "The fake LLM has no more steps"
        step = self.steps.pop(0)
        if isinstance(step, Exception):
            raise step
        return step(messages) if callable(step) else step

    async def warm_up(self) -> None:
        self.warmed_up = True

    def last_result(self) -> dict[str, Any]:
        """The tool result the model saw most recently."""
        return json.loads(self.requests[-1][-1]["content"])
