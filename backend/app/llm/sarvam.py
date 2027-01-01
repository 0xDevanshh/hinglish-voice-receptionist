"""Sarvam AI chat completions.

Docs: https://docs.sarvam.ai/api-reference/chat/chat-completions-v2
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

import httpx2

from app.llm.base import (
    LLMError,
    LLMOutOfCredits,
    LLMRateLimited,
    LLMReply,
    LLMTimeout,
    Message,
    ToolCall,
)
from app.timing import milliseconds_since

logger = logging.getLogger(__name__)

BASE_URL = "https://api.sarvam.ai"
URL = f"{BASE_URL}/v2/chat/completions"
MAX_ATTEMPTS = 3
MAX_WAIT_SECONDS = 5.0
RETRY_STATUSES = {429, 500, 502, 503, 504}


class SarvamLLM:
    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        timeout_seconds: float = 8,
        transport: httpx2.AsyncBaseTransport | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._model = model
        self._sleep = sleep
        self._has_key = bool(api_key)
        self._client = httpx2.AsyncClient(
            headers={"api-subscription-key": api_key},
            timeout=httpx2.Timeout(timeout_seconds, connect=3),
            # The default closes a connection after 5 unused seconds, which is less than most
            # patients need to answer, so nearly every reply had to connect again.
            limits=httpx2.Limits(keepalive_expiry=300),
            transport=transport,
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def warm_up(self) -> None:
        """Open the connection with a plain request, which uses no tokens."""
        started = time.perf_counter()
        try:
            await self._client.get(BASE_URL)
        except httpx2.HTTPError:
            logger.warning("llm_warm_up outcome=error")
        else:
            logger.info("llm_warm_up outcome=ok ms=%d", milliseconds_since(started))

    async def complete(self, messages: list[Message], tools: list[dict[str, Any]]) -> LLMReply:
        """Ask the model for its next message. Retrying is safe: no tool runs in here."""
        if not self._has_key:
            raise LLMError("SARVAM_API_KEY is not set")
        body = {
            "model": self._model,
            "messages": messages,
            "tools": tools,
            "tool_choice": "auto",
            "parallel_tool_calls": False,
            "temperature": 0.2,
            "max_tokens": 500,
        }
        for attempt in range(1, MAX_ATTEMPTS + 1):
            wait = 2.0 ** (attempt - 1)
            started, opened_ms, outcome = time.perf_counter(), 0, "error"

            async def trace(event: str, _: Any, started: float = started) -> None:
                nonlocal opened_ms
                if event == "connection.start_tls.complete":
                    opened_ms = milliseconds_since(started)

            try:
                response = await self._client.post(URL, json=body, extensions={"trace": trace})
                outcome = str(response.status_code)
            except httpx2.TimeoutException:
                error: LLMError = LLMTimeout("The LLM took too long")
            except httpx2.HTTPError:
                error = LLMError("The LLM could not be reached")
            else:
                if response.status_code == 200:
                    return _read_reply(response)
                error = _read_error(response)
                if response.status_code not in RETRY_STATUSES or isinstance(error, LLMOutOfCredits):
                    raise error
                wait = _retry_after(response) or wait
            finally:
                # connect_ms is 0 when an open connection was used again.
                logger.info(
                    "llm_request attempt=%d outcome=%s ms=%d connect_ms=%d",
                    attempt,
                    outcome,
                    milliseconds_since(started),
                    opened_ms,
                )
            if attempt == MAX_ATTEMPTS or wait > MAX_WAIT_SECONDS:
                raise error
            await self._sleep(wait)
        raise AssertionError("unreachable")


def _read_reply(response: httpx2.Response) -> LLMReply:
    try:
        data = response.json()
        message = data["choices"][0]["message"]
        usage = data.get("usage") or {}
        return LLMReply(
            text=message.get("content") or "",
            tool_calls=[
                ToolCall(
                    id=call["id"],
                    name=call["function"]["name"],
                    arguments=call["function"]["arguments"],
                )
                for call in message.get("tool_calls") or []
            ],
            input_tokens=usage.get("prompt_tokens", 0),
            cached_tokens=(usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0),
            output_tokens=usage.get("completion_tokens", 0),
        )
    except (ValueError, KeyError, IndexError, TypeError, AttributeError):
        raise LLMError("The LLM sent an unreadable response") from None


def _read_error(response: httpx2.Response) -> LLMError:
    try:
        code = response.json()["error"]["code"]
    except (ValueError, KeyError, TypeError):
        code = None
    if response.status_code == 402 or code == "seat_budget_exhausted_error":
        return LLMOutOfCredits("The LLM account has no credits left")
    if response.status_code == 429:
        return LLMRateLimited("The LLM rate limit was reached")
    return LLMError(f"The LLM returned HTTP {response.status_code}")


def _retry_after(response: httpx2.Response) -> float | None:
    try:
        return max(float(response.headers["retry-after"]), 0)
    except (KeyError, ValueError):
        return None
