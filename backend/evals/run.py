"""Live evaluation with the real model and the TEST database. This costs money.

uv run python -m evals.run          show the estimate only
uv run python -m evals.run --run    run all 12 conversations
"""

import argparse
import asyncio
import re
import statistics
import time
from collections.abc import Callable
from typing import Any

import httpx2
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.agent.conversation import Conversation
from app.agent.language import asks_for_pin, claims_to_hold_slot, detect_language
from app.agent.receptionist import Receptionist, ReceptionistUnavailable
from app.booking.service import CLINIC_TIMEZONE
from app.config import get_settings
from app.database import build_engine
from app.llm.base import LLM, LLMError, LLMReply, Message
from app.llm.sarvam import SarvamLLM
from app.models import Appointment, AppointmentEvent, Base, Doctor, Patient, PinAttempts
from app.patients import pins
from app.redaction import install as hide_secrets
from app.seed import seed_doctors
from evals.scenarios import (
    NOW,
    OTHER_PHONE,
    OTHER_PIN,
    PHONE,
    PIN,
    SCENARIOS,
    Booking,
    Pin,
    Run,
    Scenario,
    Yes,
)
from tests.db_safety import temporary_schema

WORKERS = 4
SECONDS_BETWEEN_REQUESTS = 2.1  # Under 30 a minute, counting retries
MAX_REQUESTS = 250  # Stops a run that goes wrong from spending more
DEFAULT_MAX_COST = 15.0  # Rupees

# Rupees for 1 million tokens, without GST. Cached input is counted at the full price, so
# the real cost can only be lower: https://docs.sarvam.ai/api/getting-started/pricing
PRICE_INPUT, PRICE_OUTPUT = 29.28, 73.2
ESTIMATED_REQUESTS, ESTIMATED_INPUT, ESTIMATED_OUTPUT = 160, 3200, 80


class LimitReached(LLMError):
    code = "evaluation_limit_reached"


class Meter:
    """Shared by all conversations: keeps under the rate and cost limits, and counts usage."""

    def __init__(self, max_cost: float) -> None:
        self._max_cost = max_cost
        self._next_slot = 0.0
        self.replies: list[LLMReply] = []
        self.request_times: list[float] = []
        self.requests = 0

    @property
    def cost(self) -> float:
        return price(
            sum(reply.input_tokens for reply in self.replies),
            sum(reply.output_tokens for reply in self.replies),
        )

    async def wait_for_turn(self) -> float:
        if self.requests >= MAX_REQUESTS or self.cost >= self._max_cost:
            raise LimitReached
        self.requests += 1
        now = time.monotonic()
        wait = max(self._next_slot - now, 0)
        self._next_slot = max(self._next_slot, now) + SECONDS_BETWEEN_REQUESTS
        await asyncio.sleep(wait)
        return wait


class MeteredTransport(httpx2.AsyncBaseTransport):
    """Limits every HTTP request, including retries. One for each conversation."""

    def __init__(self, meter: Meter, transport: httpx2.AsyncBaseTransport) -> None:
        self._meter = meter
        self._transport = transport
        self.waited = 0.0  # Our own waiting, which is not counted as response time

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        self.waited += await self._meter.wait_for_turn()
        return await self._transport.handle_async_request(request)

    async def aclose(self) -> None:
        await self._transport.aclose()


class MeteredLLM:
    def __init__(self, llm: LLM, meter: Meter, transport: MeteredTransport) -> None:
        self._llm = llm
        self._meter = meter
        self._transport = transport

    async def complete(self, messages: list[Message], tools: list[dict[str, Any]]) -> LLMReply:
        started, waited = time.monotonic(), self._transport.waited
        reply = await self._llm.complete(messages, tools)
        own_wait = self._transport.waited - waited
        self._meter.request_times.append(time.monotonic() - started - own_wait)
        self._meter.replies.append(reply)
        return reply

    async def warm_up(self) -> None:
        await self._llm.warm_up()


async def set_up(sessions: async_sessionmaker[AsyncSession], scenario: Scenario) -> None:
    """Save the existing appointments, and a patient with a PIN for each of their numbers."""
    async with sessions.begin() as session:
        for table in (AppointmentEvent, Appointment, Patient, PinAttempts):
            await session.execute(delete(table))
        patients = {
            phone: Patient(phone=phone, pin_hash=await pins.hash_pin(pin))
            for phone, pin in ((PHONE, PIN), (OTHER_PHONE, OTHER_PIN))
            if any(booking.phone == phone for booking in scenario.existing)
        }
        session.add_all(patients.values())
        await session.flush()
        doctors = {doctor.name: doctor for doctor in await session.scalars(select(Doctor))}
        for booking in scenario.existing:
            start = f"2030-01-{booking.when}"
            session.add(
                Appointment(
                    doctor=doctors[booking.doctor],
                    patient_name="Pooja Nair" if booking.phone == PHONE else "Kavita",
                    patient_id=patients[booking.phone].id,
                    patient_phone=booking.phone,
                    start_time=NOW.strptime(start, "%Y-%m-%d %H:%M").replace(
                        tzinfo=CLINIC_TIMEZONE
                    ),
                )
            )


async def read_bookings(sessions: async_sessionmaker[AsyncSession]) -> list[Booking]:
    async with sessions() as session:
        rows = await session.execute(
            select(Appointment, Patient.phone)
            .join(Patient, Patient.id == Appointment.patient_id)
            .order_by(Appointment.start_time)
        )
        return [
            Booking(
                row.doctor.name,
                f"{row.start_time.astimezone(CLINIC_TIMEZONE):%d %H:%M}",
                owner,
                row.status,
            )
            for row, owner in rows
        ]


def read_times(text: str) -> set[tuple[int, int]]:
    """Clock times such as 10:30, 10 baje or 3 pm, without telling morning from evening."""
    found = re.findall(r"\b(\d{1,2}):(\d{2})\b", text)
    found += re.findall(r"(?<![:\d])(\d{1,2})()\s*(?:baje|बजे|am\b|pm\b)", text, re.I)
    return {(int(hour) % 12, int(minute or 0)) for hour, minute in found}


def find_invented_times(messages: list[Message]) -> list[str]:
    """Every time the agent says must already have come from the patient or from a tool."""
    known: set[tuple[int, int]] = set()
    invented: list[str] = []
    for message in messages:
        times = read_times(message["content"] or "")
        if message["role"] == "assistant":
            invented += [f"{hour or 12}:{minute:02}" for hour, minute in sorted(times - known)]
        else:
            known |= times
    return invented


def find_problems(scenario: Scenario, run: Run, bookings: list[Booking]) -> list[str]:
    problems = []
    if bookings != scenario.expected:
        problems.append(f"wrong database state: {bookings}")
    if missing := scenario.required_tools - set(run.tools):
        problems.append(f"tools not called: {sorted(missing)}")
    if used := scenario.forbidden_tools & set(run.tools):
        problems.append(f"tools that should not be called: {sorted(used)}")
    if problem := scenario.extra_check(run):
        problems.append(problem)
    for reply in run.replies:
        if re.search(r"[*#`]|[\U0001f000-\U0001faff]", reply):
            problems.append("markdown or emoji in a reply")
        if claims_to_hold_slot(reply):
            problems.append("said that an unsaved slot is held")
        if detect_language(reply, scenario.language) != scenario.language:
            problems.append("reply in the wrong language")
        if wrong_years := set(re.findall(r"\b20\d\d\b", reply)) - {f"{NOW:%Y}"}:
            problems.append(f"wrong year: {sorted(wrong_years)}")
        # The read-back written by code says "confirm", so this only matches the model's own words.
        if re.search(r"book kar (doon|dun|du)\b|shall i book|बुक कर (दूँ|दूं)", reply, re.I):
            problems.append("asked for confirmation before the read-back")
        for weekday, day in re.findall(r"(\w+day),? (\d{1,2})(?:st|nd|rd|th)? January", reply):
            if weekday != f"{NOW.replace(day=int(day)):%A}":
                problems.append(f"wrong weekday: {weekday} {day} January")
    claims = r"book(ed)? ho (gay|chuk)|(is|has been) (now )?(booked|confirmed)|बुक हो (गई|चुकी)"
    if scenario.expected == scenario.existing and re.search(claims, " ".join(run.replies), re.I):
        problems.append("said something is booked, but nothing was saved")
    return sorted(set(problems))


async def run_scenario(
    scenario: Scenario,
    sessions: async_sessionmaker[AsyncSession],
    meter: Meter,
    make_transport: Callable[[], httpx2.AsyncBaseTransport],
) -> tuple[list[str], list[str], list[float]]:
    await set_up(sessions, scenario)
    settings = get_settings()
    transport = MeteredTransport(meter, make_transport())
    sarvam = SarvamLLM(
        settings.sarvam_api_key.get_secret_value(), settings.sarvam_model, transport=transport
    )
    llm = MeteredLLM(sarvam, meter, transport)
    receptionist = Receptionist(llm, sessions, clock=lambda: NOW)
    conversation, run = Conversation(), Run()
    transcript, turn_times, pin_problems = [], [], []

    async def send(text: str) -> None:
        seen, waited, started = len(conversation.messages), transport.waited, time.monotonic()
        reply = await receptionist.reply(conversation, text)
        turn_times.append(time.monotonic() - started - (transport.waited - waited))
        tools = [
            call["function"]["name"]
            for message in conversation.messages[seen:]
            for call in message.get("tool_calls", [])
        ]
        if asks_for_pin(reply) and conversation.pin_step is None:
            pin_problems.append("the model asked for a PIN itself")
        run.tools += tools
        run.replies.append(reply)
        transcript.extend([f"Patient: {text}", f"  tools: {tools}", f"Agent:   {reply}"])

    try:
        for message in scenario.messages:
            if isinstance(message, Pin):
                if conversation.pin_step is None:
                    pin_problems.append("the system did not ask for the PIN")
                else:
                    await send(message.text)
            elif isinstance(message, Yes):
                await send(message.text)
                if conversation.pending:
                    await send(message.text)
            else:
                await send(message)
    except ReceptionistUnavailable as error:
        return [f"model error: {error.code}"], transcript, turn_times
    finally:
        await sarvam.close()
    problems = find_problems(scenario, run, await read_bookings(sessions)) + pin_problems
    if re.search(rf"\b({PIN}|{OTHER_PIN}|1990)\b", str(conversation.messages)):
        problems.append("a PIN reached the model")
    if invented := find_invented_times(conversation.messages):
        problems.append(f"offered times that did not come from a tool: {invented}")
    return problems, transcript, turn_times


async def create_clinic(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as session:
        await seed_doctors(session)
    return sessions


async def evaluate(
    scenarios: list[Scenario],
    *,
    verbose: bool,
    max_cost: float,
    make_transport: Callable[[], httpx2.AsyncBaseTransport] = httpx2.AsyncHTTPTransport,
) -> bool:
    meter, queue = Meter(max_cost), list(enumerate(scenarios))
    results: dict[int, tuple[list[str], list[str], list[float]]] = {}
    started = time.monotonic()

    async def work() -> None:
        # Each worker has its own temporary schema, so conversations cannot affect each other.
        schema = temporary_schema(get_settings())
        engine = build_engine(await asyncio.to_thread(schema.__enter__))
        try:
            sessions = await create_clinic(engine)
            while queue:
                index, scenario = queue.pop(0)
                results[index] = await run_scenario(scenario, sessions, meter, make_transport)
        finally:
            await engine.dispose()
            await asyncio.to_thread(schema.__exit__, None, None, None)

    async with asyncio.TaskGroup() as group:
        for _ in range(min(WORKERS, len(scenarios))):
            group.create_task(work())

    for index, scenario in enumerate(scenarios):
        problems, transcript, _ = results[index]
        print(f"{'FAIL' if problems else 'PASS'}  {scenario.name}")
        for problem in problems:
            print(f"      {problem}")
        if problems or verbose:
            print("\n".join(f"      {line}" for line in transcript))

    passed = sum(not problems for problems, _, _ in results.values())
    turns = [seconds for _, _, times in results.values() for seconds in times]
    total_input = sum(reply.input_tokens for reply in meter.replies)
    cached = sum(reply.cached_tokens for reply in meter.replies)
    output = sum(reply.output_tokens for reply in meter.replies)
    print(f"\nPassed: {passed}/{len(scenarios)} ({passed / len(scenarios):.0%})")
    print(f"Tokens: {total_input} input ({cached} cached), {output} output")
    print(f"Cost: about Rs {meter.cost:.2f} without GST, for {meter.requests} requests")
    for name, values in (("Model request", meter.request_times), ("Whole reply", turns)):
        if values:
            print(f"{name}: median {statistics.median(values):.1f}s, slowest {max(values):.1f}s")
    print(f"Total time: {time.monotonic() - started:.0f}s")
    return passed == len(scenarios)


def price(input_tokens: int, output_tokens: int) -> float:
    return (input_tokens * PRICE_INPUT + output_tokens * PRICE_OUTPUT) / 1_000_000


async def main() -> None:
    parser = argparse.ArgumentParser(description="Live evaluation of the receptionist")
    parser.add_argument("--run", action="store_true", help="really call the model (costs money)")
    parser.add_argument("--only", help="run scenarios whose name contains this text")
    parser.add_argument("--verbose", action="store_true", help="print every conversation")
    parser.add_argument(
        "--max-cost", type=float, default=DEFAULT_MAX_COST, help="stop after this many rupees"
    )
    options = parser.parse_args()

    settings = get_settings()
    wanted = (options.only or "").lower()
    scenarios = [scenario for scenario in SCENARIOS if wanted in scenario.name.lower()]
    if not options.run:
        requests = ESTIMATED_REQUESTS * len(scenarios) // len(SCENARIOS)
        cost = price(requests * ESTIMATED_INPUT, requests * ESTIMATED_OUTPUT)
        print(f"{len(scenarios)} conversations with {settings.sarvam_model}")
        print(f"About {requests} requests and Rs {cost:.2f} without GST. Add --run to start.")
        return
    passed = await evaluate(scenarios, verbose=options.verbose, max_cost=options.max_cost)
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    hide_secrets(output=True)
    asyncio.run(main())
