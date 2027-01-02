"""One voice call, from the browser's microphone to its speaker."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from loguru import logger as pipecat_logger
from pipecat.frames.frames import ErrorFrame, OutputTransportMessageUrgentFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.services.sarvam.stt import SarvamRealtimeSTTService
from pipecat.services.sarvam.tts import SarvamTTSService
from pipecat.transports.base_transport import TransportParams
from pipecat.transports.smallwebrtc.connection import SmallWebRTCConnection
from pipecat.transports.smallwebrtc.transport import SmallWebRTCTransport
from pipecat.workers.runner import WorkerRunner

from app.agent.receptionist import Receptionist
from app.config import Settings
from app.patients.pins import is_pin
from app.timing import milliseconds_since
from app.voice.receptionist import PlaybackTracker, VoiceReceptionist, VoiceTimings

logger = logging.getLogger(__name__)

# Pipecat's own logs include everything that is said, so they stay off. We log what we need.
pipecat_logger.disable("pipecat")

CONNECT_LIMIT_SECONDS = 15
LOST_CONNECTION_SECONDS = 5

Services = tuple[FrameProcessor, FrameProcessor]


def make_sarvam_services(settings: Settings) -> Services:
    key = settings.sarvam_api_key.get_secret_value()
    stt = SarvamRealtimeSTTService(
        api_key=key,
        sample_rate=16000,
        settings=SarvamRealtimeSTTService.Settings(
            model=settings.voice_stt_model,
            language="hi-IN",
            mode="codemix",  # Hindi in Devanagari, English words in Latin letters
            stream_type=settings.voice_stt_stream_type,
            silence_duration_ms=settings.voice_silence_ms,
        ),
    )
    tts = SarvamTTSService(
        api_key=key,
        sample_rate=24000,
        settings=SarvamTTSService.Settings(
            model=settings.voice_tts_model,
            voice=settings.voice_tts_voice,
            language="hi-IN",
            pace=settings.voice_tts_pace,
            min_buffer_size=30,
        ),
    )
    return stt, tts


class Call:
    def __init__(
        self,
        connection: SmallWebRTCConnection,
        receptionist: Receptionist,
        services: Services,
        timings: VoiceTimings | None = None,
        caller_ip: str = "unknown",
    ) -> None:
        self._connection = connection
        self._agent = receptionist
        self._started = time.perf_counter()
        self._reason = "patient_left"
        self._connected = asyncio.Event()
        self._ended = asyncio.Event()

        transport = SmallWebRTCTransport(
            connection,
            TransportParams(
                audio_in_enabled=True,
                audio_out_enabled=True,
                audio_in_sample_rate=16000,
                audio_out_sample_rate=24000,
                audio_out_end_silence_secs=0,
            ),
        )
        self._voice = VoiceReceptionist(
            receptionist, on_end=self.end, timings=timings, caller_ip=caller_ip
        )
        stt, tts = services
        self._worker = PipelineWorker(
            Pipeline(
                [
                    transport.input(),
                    stt,
                    self._voice,
                    tts,
                    transport.output(),
                    PlaybackTracker(self._voice),
                ]
            ),
            params=PipelineParams(audio_in_sample_rate=16000, audio_out_sample_rate=24000),
            enable_rtvi=False,
            enable_turn_tracking=False,
            idle_timeout_secs=None,  # VoiceReceptionist ends silent calls
        )

        @transport.event_handler("on_client_connected")
        async def connected(*_: Any) -> None:
            logger.info("voice_call outcome=connected ms=%d", milliseconds_since(self._started))
            self._connected.set()
            await self._voice.begin()

        @transport.event_handler("on_client_disconnected")
        async def disconnected(*_: Any) -> None:
            self._ended.set()

        @transport.event_handler("on_app_message")
        async def message(_: Any, body: Any, *__: Any) -> None:
            await self._read_browser_message(body)

        @self._worker.event_handler("on_pipeline_error")
        async def failed(_: Any, frame: ErrorFrame) -> None:
            # Never log the text of the error: a provider may quote what was said.
            category = frame.category.value if frame.category else "unknown"
            logger.warning("voice_service processor=%s error=%s", frame.processor, category)
            if frame.processor and not frame.processor.is_usable:
                await self.end("speech_unavailable")

    async def _read_browser_message(self, body: Any) -> None:
        if not isinstance(body, dict):
            return
        if body.get("type") == "end":
            self._ended.set()
        elif body.get("type") == "delay":
            delay = body.get("ms")
            if isinstance(delay, int) and 0 <= delay < 120_000:
                self._voice.log_browser_delay(delay)
        elif body.get("type") == "typing":
            self._voice.patient_is_typing()
        elif body.get("type") == "pin":
            digits = body.get("digits")
            if isinstance(digits, str) and is_pin(digits):
                await self._voice.pin_typed(digits)

    async def end(self, reason: str) -> None:
        """End the call for a reason the patient should see."""
        if self._ended.is_set():
            return
        self._reason = reason
        await self._worker.queue_frame(
            OutputTransportMessageUrgentFrame(message={"type": "ended", "reason": reason})
        )
        self._ended.set()

    async def run(self) -> None:
        """Run until the call ends. Always closes the browser connection and paid services."""
        runner = WorkerRunner(handle_sigint=False)
        await runner.add_workers(self._worker)
        running = asyncio.create_task(runner.run())
        warming = asyncio.create_task(self._agent.warm_up())
        try:
            await self._wait_for_end(running)
        finally:
            warming.cancel()
            await asyncio.sleep(0.2)  # Lets the last message reach the browser
            await self._worker.cancel()
            await asyncio.wait({running}, timeout=10)
            running.cancel()
            await self._connection.disconnect()
            logger.info(
                "voice_call outcome=ended reason=%s seconds=%d spoken_characters=%d",
                self._reason,
                time.perf_counter() - self._started,
                self._voice.spoken_characters,
            )

    async def _wait_for_end(self, running: asyncio.Task[None]) -> None:
        last_seen = time.monotonic()
        while not self._ended.is_set() and not running.done():
            await asyncio.sleep(0.1)
            now = time.monotonic()
            # The browser sends a "ping" every second. A closed tab cannot say goodbye.
            if self._connection.is_connected():
                last_seen = now
            limit = LOST_CONNECTION_SECONDS if self._connected.is_set() else CONNECT_LIMIT_SECONDS
            if now - last_seen > limit:
                self._reason = "connection_lost"
                return


class TooManyCalls(Exception):
    pass


class CallManager:
    """Starts calls, limits how many there are, and stops them with the server."""

    def __init__(
        self,
        receptionist: Receptionist,
        make_services: Callable[[], Services],
        max_calls: int,
        timings: VoiceTimings | None = None,
    ) -> None:
        self._receptionist = receptionist
        self._make_services = make_services
        self._max_calls = max_calls
        self._timings = timings
        self._calls: set[asyncio.Task[None]] = set()
        self._starting = 0

    @property
    def active(self) -> int:
        return len(self._calls) + self._starting

    @property
    def full(self) -> bool:
        return self.active >= self._max_calls

    async def start(self, sdp: str, caller_ip: str = "unknown") -> str:
        """Answer a browser's offer. The call then runs on its own."""
        if self.full:
            raise TooManyCalls
        if "m=audio" not in sdp:
            raise ValueError("The offer has no audio")
        self._starting += 1
        connection = SmallWebRTCConnection()
        try:
            await connection.initialize(sdp=sdp, type="offer")
            call = Call(
                connection, self._receptionist, self._make_services(), self._timings, caller_ip
            )
            answer = connection.get_answer()
            if answer is None:
                raise RuntimeError("No WebRTC answer")
        except BaseException:
            await connection.disconnect()
            raise
        finally:
            self._starting -= 1
        task = asyncio.create_task(self._run(call.run))
        self._calls.add(task)
        task.add_done_callback(self._calls.discard)
        return answer["sdp"]

    async def _run(self, run: Callable[[], Awaitable[None]]) -> None:
        try:
            await run()
        except Exception as error:
            logger.error("voice_call outcome=error type=%s", type(error).__name__)

    async def close(self) -> None:
        for call in self._calls:
            call.cancel()
        if self._calls:
            await asyncio.wait(set(self._calls), timeout=15)
