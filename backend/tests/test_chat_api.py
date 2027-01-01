import asyncio
from collections.abc import AsyncIterator

import pytest
from httpx2 import ASGITransport, AsyncClient

from app.agent.receptionist import Receptionist
from app.chat import (
    MAX_MESSAGE_LENGTH,
    MAX_MESSAGES_PER_SESSION,
    ChatError,
    SessionStore,
    get_receptionist,
    get_session_store,
)
from app.llm.base import LLMOutOfCredits, LLMReply
from app.main import app
from tests.fake_llm import FakeLLM, say

pytestmark = pytest.mark.anyio


class FakeClock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def llm() -> FakeLLM:
    return FakeLLM()


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
async def client(llm: FakeLLM, clock: FakeClock) -> AsyncIterator[AsyncClient]:
    store = SessionStore(max_sessions=2, lifetime_seconds=60, clock=clock)
    receptionist = Receptionist(llm, lambda: None)
    app.dependency_overrides[get_receptionist] = lambda: receptionist
    app.dependency_overrides[get_session_store] = lambda: store
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
    app.dependency_overrides.clear()


async def test_chat_remembers_earlier_messages(client: AsyncClient, llm: FakeLLM) -> None:
    llm.add(say("Namaste"), say("Ji"))

    first = (await client.post("/chat", json={"message": "Hello"})).json()
    second = await client.post(
        "/chat", json={"message": "Doctor?", "session_id": first["session_id"]}
    )

    assert first["reply"] == "Namaste"
    assert len(first["session_id"]) >= 40
    assert second.json() == {"session_id": first["session_id"], "reply": "Ji"}
    assert [m["content"] for m in llm.requests[1][1:]] == ["Hello", "Namaste", "Doctor?"]


async def test_sessions_are_separate(client: AsyncClient, llm: FakeLLM) -> None:
    llm.add(say("A"), say("B"))

    first = (await client.post("/chat", json={"message": "first"})).json()
    second = (await client.post("/chat", json={"message": "second"})).json()

    assert first["session_id"] != second["session_id"]
    assert [m["content"] for m in llm.requests[1][1:]] == ["second"]


@pytest.mark.parametrize("message", ["", "   ", "x" * (MAX_MESSAGE_LENGTH + 1)])
async def test_message_length_is_limited(client: AsyncClient, message: str) -> None:
    assert (await client.post("/chat", json={"message": message})).status_code == 422


async def test_session_expires_and_ids_cannot_be_chosen(
    client: AsyncClient, llm: FakeLLM, clock: FakeClock
) -> None:
    llm.add(say("Namaste"))
    session_id = (await client.post("/chat", json={"message": "Hello"})).json()["session_id"]
    clock.now = 61

    for old_or_unknown in (session_id, "my-own-id"):
        response = await client.post(
            "/chat", json={"message": "Hello", "session_id": old_or_unknown}
        )
        assert (response.status_code, response.json()["error"]) == (404, "chat_expired")


async def test_number_of_sessions_and_messages_is_limited(
    client: AsyncClient, llm: FakeLLM
) -> None:
    llm.add(*[say("Ji")] * (MAX_MESSAGES_PER_SESSION + 1))
    await client.post("/chat", json={"message": "Hello"})
    session_id = (await client.post("/chat", json={"message": "Hello"})).json()["session_id"]

    third = await client.post("/chat", json={"message": "Hello"})
    assert (third.status_code, third.json()["error"]) == (503, "too_many_chats")

    body = {"message": "Hello", "session_id": session_id}
    for _ in range(MAX_MESSAGES_PER_SESSION - 1):
        assert (await client.post("/chat", json=body)).status_code == 200
    last = await client.post("/chat", json=body)
    assert (last.status_code, last.json()["error"]) == (409, "chat_too_long")


async def test_one_message_at_a_time(client: AsyncClient, llm: FakeLLM) -> None:
    llm.add(say("Namaste"))
    session_id = (await client.post("/chat", json={"message": "Hello"})).json()["session_id"]
    body = {"message": "Hello", "session_id": session_id}
    started, finish = asyncio.Event(), asyncio.Event()

    async def slow_reply(*_: object) -> LLMReply:
        started.set()
        await finish.wait()
        return say("Ji")

    llm.complete = slow_reply
    first = asyncio.create_task(client.post("/chat", json=body))
    await started.wait()
    second = await client.post("/chat", json=body)
    finish.set()

    assert (second.status_code, second.json()["error"]) == (409, "still_replying")
    assert (await first).status_code == 200


async def test_llm_error_is_polite_and_keeps_the_chat(client: AsyncClient, llm: FakeLLM) -> None:
    llm.add(LLMOutOfCredits("hidden-value"), say("Ji"))

    failed = await client.post("/chat", json={"message": "I need an appointment for today"})

    assert failed.status_code == 503
    assert failed.json()["error"] == "llm_out_of_credits"
    assert failed.json()["message"].startswith("Sorry, I cannot reply right now.")
    assert "hidden-value" not in failed.text
    body = {"message": "Hello", "session_id": failed.json()["session_id"]}
    assert (await client.post("/chat", json=body)).json()["reply"] == "Ji"


def test_busy_sessions_do_not_expire() -> None:
    clock = FakeClock()
    store = SessionStore(lifetime_seconds=60, clock=clock)
    session = store.open(None)
    session.busy = True
    clock.now = 100
    assert store.open(session.id) is session
    session.busy = False
    with pytest.raises(ChatError):
        store.open(session.id)


async def test_frontend_may_post(client: AsyncClient) -> None:
    def preflight(origin: str) -> dict[str, str]:
        return {
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        }

    allowed = await client.options("/chat", headers=preflight("http://localhost:3000"))
    refused = await client.options("/chat", headers=preflight("http://unknown.example"))

    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert "access-control-allow-origin" not in refused.headers
