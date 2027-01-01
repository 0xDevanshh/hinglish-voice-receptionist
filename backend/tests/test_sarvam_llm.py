import json

import httpx2
import pytest

from app.llm.base import LLMError, LLMOutOfCredits, LLMRateLimited, LLMTimeout
from app.llm.sarvam import SarvamLLM

pytestmark = pytest.mark.anyio

KEY = "hidden-key"
MESSAGES = [{"role": "user", "content": "hidden-message"}]
OK_BODY = {
    "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": "Namaste"}}],
    "usage": {
        "prompt_tokens": 12,
        "completion_tokens": 3,
        "prompt_tokens_details": {"cached_tokens": 8},
    },
}


def error_body(code: str) -> dict:
    return {"error": {"code": code, "message": "hidden-detail"}}


def failed(status: int, code: str) -> httpx2.Response:
    return httpx2.Response(status, json=error_body(code))


def make_llm(*responses: httpx2.Response | Exception) -> tuple[SarvamLLM, list, list]:
    remaining, requests, waits = list(responses), [], []

    def handle(request: httpx2.Request) -> httpx2.Response:
        requests.append(request)
        response = remaining.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    llm = SarvamLLM(KEY, "test-model", transport=httpx2.MockTransport(handle), sleep=sleep)
    return llm, requests, waits


async def test_request_and_text_reply() -> None:
    llm, requests, _ = make_llm(httpx2.Response(200, json=OK_BODY))

    reply = await llm.complete(MESSAGES, [{"type": "function"}])

    assert (reply.text, reply.tool_calls) == ("Namaste", [])
    assert (reply.input_tokens, reply.cached_tokens, reply.output_tokens) == (12, 8, 3)
    assert str(requests[0].url) == "https://api.sarvam.ai/v2/chat/completions"
    assert requests[0].headers["api-subscription-key"] == KEY
    body = json.loads(requests[0].content)
    assert (body["model"], body["messages"]) == ("test-model", MESSAGES)


async def test_tool_call_reply() -> None:
    call = {"id": "call-1", "type": "function", "function": {"name": "x", "arguments": "{}"}}
    message = {"role": "assistant", "content": None, "tool_calls": [call]}
    llm, _, _ = make_llm(httpx2.Response(200, json={"choices": [{"message": message}]}))

    reply = await llm.complete(MESSAGES, [])

    assert reply.text == ""
    assert [(c.id, c.name, c.arguments) for c in reply.tool_calls] == [("call-1", "x", "{}")]


@pytest.mark.parametrize(
    "first",
    [
        httpx2.Response(429, json=error_body("rate_limit_exceeded_error")),
        httpx2.Response(500, json=error_body("internal_server_error")),
        httpx2.Response(503, text="not json"),
        httpx2.ReadTimeout("slow"),
        httpx2.ConnectError("down"),
    ],
    ids=["429", "500", "503", "timeout", "connection"],
)
async def test_temporary_errors_are_retried(first: httpx2.Response | Exception) -> None:
    llm, requests, waits = make_llm(first, httpx2.Response(200, json=OK_BODY))

    assert (await llm.complete(MESSAGES, [])).text == "Namaste"
    assert len(requests) == 2
    assert waits == [1]


@pytest.mark.parametrize(
    ("response", "error_type", "attempts"),
    [
        (lambda: failed(429, "rate_limit_exceeded_error"), LLMRateLimited, 3),
        (lambda: httpx2.Response(429, headers={"retry-after": "60"}), LLMRateLimited, 1),
        (lambda: failed(429, "seat_budget_exhausted_error"), LLMOutOfCredits, 1),
        (lambda: failed(402, "insufficient_quota_error"), LLMOutOfCredits, 1),
        (lambda: failed(403, "invalid_api_key_error"), LLMError, 1),
        (lambda: httpx2.Response(503), LLMError, 3),
        (lambda: httpx2.ReadTimeout("hidden-detail"), LLMTimeout, 3),
        (lambda: httpx2.Response(200, text="hidden-detail"), LLMError, 1),
        (lambda: httpx2.Response(200, json={"choices": []}), LLMError, 1),
    ],
    ids=["429", "429-long-wait", "budget", "402", "403", "503", "timeout", "not-json", "empty"],
)  # fmt: skip
async def test_lasting_errors(response, error_type: type[LLMError], attempts: int) -> None:
    llm, requests, _ = make_llm(*(response() for _ in range(3)))

    with pytest.raises(LLMError) as error:
        await llm.complete(MESSAGES, [])

    assert error.type is error_type
    assert len(requests) == attempts
    assert "hidden" not in str(error.value)


async def test_missing_key_makes_no_request() -> None:
    with pytest.raises(LLMError):
        await SarvamLLM("", "test-model").complete(MESSAGES, [])
