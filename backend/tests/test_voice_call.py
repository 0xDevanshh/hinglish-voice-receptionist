"""Real WebRTC calls on this computer, with fake speech services."""

import asyncio
import json
from collections.abc import AsyncIterator
from types import SimpleNamespace

import pytest
from aiortc import RTCPeerConnection, RTCSessionDescription
from aiortc.mediastreams import AudioStreamTrack
from httpx2 import AsyncClient
from pipecat.frames.frames import Frame, TTSAudioRawFrame, TTSSpeakFrame, TTSStoppedFrame
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pydantic import SecretStr

from app.agent.receptionist import Receptionist
from app.main import app
from app.patients import pins
from app.voice import api, call
from app.voice.call import CallManager
from app.voice.receptionist import VoiceTimings
from tests.dashboard import make_client
from tests.fake_llm import FakeLLM

pytestmark = pytest.mark.anyio


class FakeService(FrameProcessor):
    """Stands in for a paid service, and remembers whether it was closed."""

    closed = False

    async def process_frame(self, frame: Frame, direction: FrameDirection) -> None:
        await super().process_frame(frame, direction)
        if isinstance(frame, TTSSpeakFrame):
            audio = b"\x00\x20" * 24000 * 6
            await self.push_frame(TTSAudioRawFrame(audio, 24000, 1))
            await self.push_frame(TTSStoppedFrame())
        else:
            await self.push_frame(frame, direction)

    async def cleanup(self) -> None:
        await super().cleanup()
        self.closed = True


class Browser:
    """What the web page does, in Python."""

    def __init__(self, client: AsyncClient) -> None:
        self._client = client
        self.pc = RTCPeerConnection()
        self.pc.addTrack(AudioStreamTrack())
        self.channel = self.pc.createDataChannel("call")
        self.messages: list[dict] = []
        self._pings: asyncio.Task | None = None
        self.channel.on("message", lambda text: self.messages.append(json.loads(text)))
        self.channel.on("open", self._start_pings)

    def _start_pings(self) -> None:
        async def ping() -> None:
            while True:
                self.channel.send("ping")
                await asyncio.sleep(0.5)

        self._pings = asyncio.create_task(ping())

    async def dial(self) -> int:
        await self.pc.setLocalDescription(await self.pc.createOffer())
        response = await self._client.post(
            "/voice/calls", json={"sdp": self.pc.localDescription.sdp}
        )
        if response.status_code == 200:
            answer = RTCSessionDescription(response.json()["sdp"], "answer")
            await self.pc.setRemoteDescription(answer)
        return response.status_code

    async def vanish(self) -> None:
        """Like a crashed tab: pings stop, and nobody says goodbye."""
        if self._pings:
            self._pings.cancel()

    async def close(self) -> None:
        await self.vanish()
        await self.pc.close()

    async def until_message(self, **expected: str) -> None:
        async with asyncio.timeout(10):
            while not any(expected.items() <= message.items() for message in self.messages):
                await asyncio.sleep(0.02)


@pytest.fixture
async def line(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[SimpleNamespace]:
    services: list[FakeService] = []

    def make_services() -> tuple[FakeService, FakeService]:
        pair = FakeService(), FakeService()
        services.extend(pair)
        return pair

    monkeypatch.setattr(call, "LOST_CONNECTION_SECONDS", 0.5)
    monkeypatch.setattr(
        api,
        "get_settings",
        lambda: SimpleNamespace(sarvam_api_key=SecretStr("fake"), environment="development"),
    )
    timings = VoiceTimings(silence_warning=60, silence_limit=90)
    manager = CallManager(Receptionist(FakeLLM(), lambda: None), make_services, 1, timings)

    async def no_warm_up() -> None: ...

    monkeypatch.setattr(manager._receptionist, "warm_up", no_warm_up)
    app.dependency_overrides[api.get_call_manager] = lambda: manager
    async with make_client() as client:
        yield SimpleNamespace(client=client, manager=manager, services=services)
    await manager.close()
    app.dependency_overrides.clear()


async def until_ended(line: SimpleNamespace) -> None:
    async with asyncio.timeout(12):
        while line.manager.active:
            await asyncio.sleep(0.02)
    assert line.services and all(service.closed for service in line.services)


async def test_call_connects_and_closing_the_page_ends_it(line: SimpleNamespace) -> None:
    browser = Browser(line.client)
    assert await browser.dial() == 200
    await browser.until_message(type="state", state="speaking")
    assert any("AI assistant" in message.get("text", "") for message in browser.messages)

    second = Browser(line.client)
    assert await second.dial() == 503  # Only one line in this test
    await second.close()

    await browser.close()
    await until_ended(line)


async def test_end_button_stops_everything(line: SimpleNamespace) -> None:
    browser = Browser(line.client)
    await browser.dial()
    await browser.until_message(type="state", state="speaking")

    browser.channel.send('{"type": "end"}')
    await until_ended(line)
    await browser.close()


async def test_crashed_page_ends_the_call(line: SimpleNamespace) -> None:
    browser = Browser(line.client)
    await browser.dial()
    await browser.until_message(type="state", state="speaking")

    await browser.vanish()
    await until_ended(line)
    await browser.close()


async def test_page_that_never_connects_is_dropped(
    line: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(call, "CONNECT_LIMIT_SECONDS", 0.5)
    browser = Browser(line.client)
    await browser.pc.setLocalDescription(await browser.pc.createOffer())
    offer = {"sdp": browser.pc.localDescription.sdp}

    assert (await line.client.post("/voice/calls", json=offer)).status_code == 200
    await until_ended(line)
    await browser.close()


async def test_stopping_the_server_ends_calls(line: SimpleNamespace) -> None:
    browser = Browser(line.client)
    await browser.dial()
    await browser.until_message(type="state", state="speaking")

    await line.manager.close()
    await until_ended(line)
    await browser.close()


async def test_other_websites_cannot_start_a_call(line: SimpleNamespace) -> None:
    line.client.headers["Origin"] = "https://evil.example"
    response = await line.client.post("/voice/calls", json={"sdp": "m=audio"})

    assert (response.status_code, response.json()["error"]) == (403, "cross_site_request")


async def test_call_needs_the_pin_secret(
    line: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pins, "is_configured", lambda: False)
    response = await line.client.post("/voice/calls", json={"sdp": "m=audio"})

    assert (response.status_code, response.json()["error"]) == (503, "voice_not_configured")
    assert line.services == []


async def test_keypad_messages(line: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    typed = []

    async def remember(_: object, digits: str) -> None:
        typed.append(digits)

    monkeypatch.setattr(call.VoiceReceptionist, "pin_typed", remember)
    browser = Browser(line.client)
    await browser.dial()
    await browser.until_message(type="state", state="speaking")
    for digits in ("12", "12345", 4241, "४२४१", None, "4241"):
        browser.channel.send(json.dumps({"type": "pin", "digits": digits}))
    browser.channel.send('{"type": "typing"}')
    async with asyncio.timeout(5):
        while not typed:
            await asyncio.sleep(0.02)

    assert typed == ["4241"]
    await browser.close()
    await until_ended(line)


async def test_bad_offer_is_rejected_and_frees_the_line(line: SimpleNamespace) -> None:
    response = await line.client.post("/voice/calls", json={"sdp": "not an offer"})

    assert response.status_code == 400
    assert line.manager.active == 0
