"""The tools the model can call. Every tool uses the booking service.

Only `confirm_pending_action` changes the database, and only after the patient has sent a
new message since the details were read back. That rule is checked here, not in the prompt.
"""

import asyncio
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.conversation import (
    ActionKind,
    Conversation,
    FoundAppointment,
    PendingAction,
    Reply,
)
from app.agent.language import (
    Language,
    plain_doctor_name,
    refuses,
    say,
    say_date,
    say_datetime,
    say_day,
    say_phone,
)
from app.booking import service
from app.booking.errors import (
    AppointmentNotActive,
    BookingError,
    InvalidPhoneNumber,
    OutsideSchedule,
    PastTime,
    SlotUnavailable,
)
from app.booking.service import CLINIC_TIMEZONE
from app.booking.validation import normalize_name, normalize_phone
from app.database import DatabaseNotConfigured
from app.models import Appointment, AppointmentSource, AppointmentStatus, Doctor, DoctorSchedule
from app.timing import milliseconds_since, record_database

logger = logging.getLogger(__name__)

MAX_SLOTS = 3
MAX_APPOINTMENTS = 5
LOOKUP_TIMEOUT_SECONDS = 6
LOOKUP_ATTEMPTS = 2
SAVE_TIMEOUT_SECONDS = 10
DOCTORS_CACHE_SECONDS = 60
DATABASE_ERRORS = (SQLAlchemyError, DatabaseNotConfigured, OSError, TimeoutError)

SessionFactory = Callable[[], AsyncSession]
Clinic = tuple[list[Doctor], dict[int, list[DoctorSchedule]]]
Result = dict[str, Any]


@dataclass(frozen=True)
class ToolOutcome:
    result: Result  # For the model
    reply: Reply | None = None  # If set, code answers the patient and the turn ends


# Arguments. Pydantic both describes them to the model and validates what it sends.

ClockTime = Annotated[
    str, Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$", description="24-hour HH:MM")
]
DoctorId = Annotated[int, Field(ge=1, le=2_147_483_647, description="ID from list_doctors")]
DateArg = Annotated[date, Field(description="YYYY-MM-DD")]
Phone = Annotated[str, Field(max_length=30, description="The phone number the patient gave")]
AppointmentNumber = Annotated[int, Field(description="Number from find_appointments")]


class NoArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FreeSlotsArgs(NoArgs):
    doctor_id: DoctorId
    date: DateArg
    wanted_time: ClockTime | None = Field(
        None, description="The exact HH:MM the patient asked for, if any"
    )
    after: ClockTime | None = Field(None, description="Only slots at or after this HH:MM")
    before: ClockTime | None = Field(None, description="Only slots before this HH:MM")


class FindAppointmentsArgs(NoArgs):
    patient_phone: Phone


class PrepareBookingArgs(NoArgs):
    doctor_id: DoctorId
    date: DateArg
    time: ClockTime
    patient_name: str = Field(max_length=200, description="The name the patient gave")
    patient_phone: Phone


class PrepareRescheduleArgs(NoArgs):
    appointment_number: AppointmentNumber
    new_date: DateArg
    new_time: ClockTime


class PrepareCancellationArgs(NoArgs):
    appointment_number: AppointmentNumber


class Toolbox:
    def __init__(
        self,
        open_session: SessionFactory,
        clock: Callable[[], datetime],
        open_read_session: SessionFactory | None = None,
    ) -> None:
        self._open_session = open_session
        self._open_read_session = open_read_session or open_session
        self._clock = clock
        self._clinic: Clinic | None = None
        self._clinic_loaded_at = 0.0
        self._saves: set[asyncio.Task[ToolOutcome]] = set()
        self._tools: dict[
            str, tuple[type[NoArgs], str, Callable[[Conversation, Any], Awaitable[ToolOutcome]]]
        ] = {
            "list_doctors": (
                NoArgs,
                "List the clinic's doctors with their speciality and weekly working hours.",
                self._list_doctors,
            ),
            "get_free_slots": (
                FreeSlotsArgs,
                "Get up to 3 free slots for a doctor on a date. Pass wanted_time to check one "
                "time. Use after and before for a part of the day, or to see more slots.",
                self._get_free_slots,
            ),
            "find_appointments": (
                FindAppointmentsArgs,
                "Find a patient's upcoming appointments by phone number.",
                self._find_appointments,
            ),
            "prepare_booking": (
                PrepareBookingArgs,
                "Check a new booking and read its details back to the patient. Saves nothing. "
                "Call again with new details if the patient changes anything.",
                self._prepare_booking,
            ),
            "prepare_reschedule": (
                PrepareRescheduleArgs,
                "Check a new time for an appointment, with the same doctor, and read it back "
                "to the patient. Saves nothing.",
                self._prepare_reschedule,
            ),
            "prepare_cancellation": (
                PrepareCancellationArgs,
                "Read back the appointment the patient wants to cancel. Saves nothing.",
                self._prepare_cancellation,
            ),
            "confirm_pending_action": (
                NoArgs,
                "Save the prepared action. Call only after the patient has clearly agreed to "
                "the details that were read back.",
                self._confirm,
            ),
            "discard_pending_action": (
                NoArgs,
                "Forget the prepared action because the patient does not want it.",
                self._discard,
            ),
        }
        self.definitions = [
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": description,
                    "parameters": args.model_json_schema(),
                },
            }
            for name, (args, description, _) in self._tools.items()
        ]

    async def run(self, conversation: Conversation, name: str, arguments: str) -> ToolOutcome:
        """Validate and run one tool call. Problems become results the model can explain."""
        if name not in self._tools:
            logger.warning("tool=unknown outcome=unknown_tool")
            return ToolOutcome({"error": "unknown_tool"})

        args_type, _, handler = self._tools[name]
        started = time.perf_counter()
        try:
            with record_database() as database:
                args = args_type.model_validate_json(arguments or "{}")
                outcome = await handler(conversation, args)
        except ValidationError as error:
            fields = sorted({str(e["loc"][0]) if e["loc"] else "arguments" for e in error.errors()})
            outcome = ToolOutcome({"error": "invalid_arguments", "fields": fields})
        except BookingError as error:
            outcome = ToolOutcome({"error": error.code, "message": error.message})
        except DATABASE_ERRORS:
            outcome = ToolOutcome(
                {"error": "database_unavailable", "message": "Technical problem. Try again later."}
            )
        # Never log arguments or results: they can contain names and phone numbers.
        logger.info(
            "tool=%s outcome=%s ms=%d %s",
            name,
            outcome.result.get("error", "ok"),
            milliseconds_since(started),
            database,
        )
        return outcome

    async def finish_saves(self) -> None:
        """Wait for saves that are still running, for example before the server stops."""
        if self._saves:
            await asyncio.wait(self._saves)

    # Looking things up

    async def _look_up[T](self, read: Callable[[AsyncSession], Awaitable[T]]) -> T:
        """Read from the database, trying once more after a connection problem.

        Only for lookups. Repeating a save like this could book twice.
        """
        attempt = 1
        while True:
            try:
                async with (
                    asyncio.timeout(LOOKUP_TIMEOUT_SECONDS),
                    self._open_read_session() as session,
                ):
                    return await read(session)
            except DATABASE_ERRORS as error:
                logger.warning("lookup attempt=%d error=%s", attempt, type(error).__name__)
                if attempt == LOOKUP_ATTEMPTS:
                    raise
                attempt += 1

    async def load_clinic(self) -> Clinic:
        """Doctors and working hours, which rarely change, so they are kept for a minute."""
        if self._clinic and time.monotonic() - self._clinic_loaded_at < DOCTORS_CACHE_SECONDS:
            return self._clinic

        async def read(session: AsyncSession) -> Clinic:
            return await service.list_doctors(session), await service.get_weekly_hours(session)

        self._clinic = await self._look_up(read)
        self._clinic_loaded_at = time.monotonic()
        return self._clinic

    async def _list_doctors(self, _: Conversation, __: NoArgs) -> ToolOutcome:
        doctors, hours = await self.load_clinic()
        return ToolOutcome(
            {
                "doctors": [
                    {
                        "doctor_id": doctor.id,
                        "name": plain_doctor_name(doctor.name),
                        "speciality": doctor.speciality,
                        "working_hours": _describe_hours(hours.get(doctor.id, [])),
                        "next_working_dates_after_today": _next_working_dates(
                            hours.get(doctor.id, []), self._clock()
                        ),
                    }
                    for doctor in doctors
                ],
                "note": "Working hours are not free slots. Before you offer or suggest any time, "
                "call get_free_slots.",
            }
        )

    async def _get_free_slots(self, conversation: Conversation, args: FreeSlotsArgs) -> ToolOutcome:
        slots = await self._look_up(
            lambda session: service.get_free_slots(
                session, args.doctor_id, args.date, now=self._clock()
            )
        )
        matching = [
            slot
            for slot in slots
            if (args.after or "00:00") <= f"{slot:%H:%M}" < (args.before or "24:00")
        ]
        result: Result = {"date": say_date(args.date)}
        if args.wanted_time:
            wanted = _clinic_time(args.date, args.wanted_time)
            result["wanted_time"] = args.wanted_time
            result["wanted_time_is_free"] = wanted in slots
            if wanted in slots:
                result["next_step"] = (
                    "If the patient wants this time: with their name and phone number, call "
                    "prepare_booking now, without asking first. Otherwise ask for what is missing."
                )
            matching.sort(key=lambda slot: abs(slot - wanted))
        result["some_free_slots"] = [f"{slot:%H:%M}" for slot in sorted(matching[:MAX_SLOTS])]
        if len(matching) > MAX_SLOTS:
            result["note"] = "There are more free slots. Other times may be free too."
        if not slots:
            _note_unavailable(conversation, args.date)
            result["note"] = (
                "The doctor is closed or full on this date; see working_hours in list_doctors. "
                "First tell the patient that, and ask if another date is fine."
            )
        elif not matching:
            result["note"] = (
                "No free slots in this part of the day, but there are others on this date."
            )
        return ToolOutcome(result)

    async def _find_appointments(
        self, conversation: Conversation, args: FindAppointmentsArgs
    ) -> ToolOutcome:
        phone = _check_phone(conversation, args.patient_phone)
        appointments = await self._look_up(
            lambda session: service.find_upcoming_appointments(session, phone, now=self._clock())
        )
        # Changes can only be made to appointments found here, so the model cannot make up an ID.
        conversation.found = {
            number: FoundAppointment(
                id=appointment.id,
                phone=phone,
                doctor_id=appointment.doctor_id,
                doctor_name=plain_doctor_name(appointment.doctor.name),
                patient_name=appointment.patient_name,
                start_time=appointment.start_time.astimezone(CLINIC_TIMEZONE),
            )
            for number, appointment in enumerate(appointments[:MAX_APPOINTMENTS], start=1)
        }
        return ToolOutcome(
            {
                "appointments": [
                    {
                        "appointment_number": number,
                        "doctor_id": found.doctor_id,
                        "doctor": found.doctor_name,
                        "patient_name": found.patient_name,
                        "when": say_datetime(found.start_time, Language.ENGLISH),
                    }
                    for number, found in conversation.found.items()
                ]
            }
        )

    # Preparing a change. Nothing is saved.

    async def _prepare_booking(
        self, conversation: Conversation, args: PrepareBookingArgs
    ) -> ToolOutcome:
        if blocked := await self._settle_unknown_result(conversation):
            return blocked
        name = normalize_name(args.patient_name)
        phone = _check_phone(conversation, args.patient_phone)
        start_time = _clinic_time(args.date, args.time)
        try:
            doctor, start_time = await self._look_up(
                lambda session: service.check_slot(
                    session, args.doctor_id, start_time, now=self._clock()
                )
            )
        except (SlotUnavailable, OutsideSchedule, PastTime) as error:
            conversation.pending = None  # The patient no longer wants the earlier details.
            return await self._explain_slot_error(conversation, error, args.doctor_id, start_time)
        if question := await self._ask_about_other_date(conversation, doctor, start_time):
            return question
        return self._read_back(
            conversation,
            PendingAction(
                kind=ActionKind.BOOK,
                appointment_id=uuid.uuid4(),
                doctor_id=doctor.id,
                doctor_name=plain_doctor_name(doctor.name),
                patient_name=name,
                phone=phone,
                start_time=start_time,
            ),
        )

    async def _prepare_reschedule(
        self, conversation: Conversation, args: PrepareRescheduleArgs
    ) -> ToolOutcome:
        if blocked := await self._settle_unknown_result(conversation):
            return blocked
        found = conversation.found.get(args.appointment_number)
        if found is None:
            return _unknown_appointment_number()
        start_time = _clinic_time(args.new_date, args.new_time)
        if start_time == found.start_time:
            return ToolOutcome({"error": "same_time", "message": "It is already at this time."})
        try:
            doctor, start_time = await self._look_up(
                lambda session: service.check_slot(
                    session, found.doctor_id, start_time, now=self._clock()
                )
            )
        except (SlotUnavailable, OutsideSchedule, PastTime) as error:
            conversation.pending = None
            return await self._explain_slot_error(conversation, error, found.doctor_id, start_time)
        if question := await self._ask_about_other_date(conversation, doctor, start_time):
            return question
        return self._read_back(
            conversation, _change(ActionKind.RESCHEDULE, found, start_time=start_time)
        )

    async def _prepare_cancellation(
        self, conversation: Conversation, args: PrepareCancellationArgs
    ) -> ToolOutcome:
        if blocked := await self._settle_unknown_result(conversation):
            return blocked
        found = conversation.found.get(args.appointment_number)
        if found is None:
            return _unknown_appointment_number()
        return self._read_back(
            conversation, _change(ActionKind.CANCEL, found, start_time=found.start_time)
        )

    async def _ask_about_other_date(
        self, conversation: Conversation, doctor: Doctor, start_time: datetime
    ) -> ToolOutcome | None:
        """Stop an action for a date the patient has not asked for or agreed to, and ask."""
        wanted = conversation.requested_dates
        if not wanted or start_time.date() in wanted:
            return None
        conversation.pending = None
        asked = min(wanted)
        reason = await self._why_not(doctor.id, asked)
        text = say(
            f"ask_date_{reason}",
            conversation.language,
            doctor=plain_doctor_name(doctor.name),
            asked=say_day(asked, conversation.language),
            when=say_datetime(start_time, conversation.language),
        )
        return ToolOutcome(
            {
                "error": "patient_has_not_agreed_to_this_date",
                "message": "Nothing was prepared. The patient was asked about the other date. If "
                "they agree, call the prepare tool again.",
            },
            Reply(text, offers=start_time.date()),
        )

    async def _why_not(self, doctor_id: int, day: date) -> str:
        """Why the date the patient asked for is not being used."""
        try:
            _, hours = await self.load_clinic()
            if day.weekday() not in {period.weekday for period in hours.get(doctor_id, [])}:
                return "closed"
            slots = await self._look_up(
                lambda session: service.get_free_slots(session, doctor_id, day, now=self._clock())
            )
        except (BookingError, *DATABASE_ERRORS):
            return "different"
        return "different" if slots else "full"

    def _read_back(self, conversation: Conversation, pending: PendingAction) -> ToolOutcome:
        """Replace the pending action, and read exactly what will be saved to the patient."""
        pending.prepared_at = conversation.patient_messages
        pending.read_back_at = None
        conversation.pending = pending
        text = _say_action("read_back", pending, conversation.language)
        return ToolOutcome(
            {"status": "read_back_to_patient", "saved": False}, Reply(text, asks_about=pending)
        )

    # Confirming

    async def _confirm(self, conversation: Conversation, _: NoArgs) -> ToolOutcome:
        pending = conversation.pending
        if pending is None:
            if conversation.last_completed:
                return ToolOutcome(
                    {
                        "error": "already_done",
                        "message": f"The last {conversation.last_completed} action was already "
                        "saved. Nothing new was saved now.",
                    }
                )
            return ToolOutcome(
                {"error": "nothing_to_confirm", "message": "Call a prepare tool first."}
            )
        heard_at = pending.read_back_at
        if conversation.patient_messages <= (heard_at or pending.prepared_at):
            return ToolOutcome(
                {
                    "error": "patient_has_not_answered",
                    "message": "Wait for the patient to agree to the details. Nothing was saved.",
                }
            )
        if heard_at is None:
            # The patient interrupted the details, so their "haan" cannot count as agreement.
            return self._read_back(conversation, pending)
        if refuses(conversation.last_patient_message):
            return ToolOutcome(
                {
                    "error": "patient_did_not_agree",
                    "message": "The patient said no. Ask what they would like to change.",
                }
            )

        # Nothing may stop a save halfway: not an interruption, and not the end of a call.
        save = asyncio.create_task(self._carry_out(conversation, pending))
        self._saves.add(save)
        save.add_done_callback(self._saves.discard)
        return await asyncio.shield(save)

    async def _carry_out(self, conversation: Conversation, pending: PendingAction) -> ToolOutcome:
        if pending.result_unknown:
            saved = await self._was_saved(pending)
            if saved is None:
                return self._report_problem(conversation, pending, "result_unknown")
            if saved:
                return self._complete(conversation, pending)

        try:
            async with asyncio.timeout(SAVE_TIMEOUT_SECONDS), self._open_session() as session:
                await self._save(session, pending, _actor(conversation))
        except (SlotUnavailable, AppointmentNotActive) as error:
            # After an unknown result, this can mean that our own earlier save worked.
            if pending.result_unknown and await self._was_saved(pending):
                return self._complete(conversation, pending)
            conversation.pending = None
            if isinstance(error, SlotUnavailable):
                return await self._explain_slot_error(
                    conversation, error, pending.doctor_id, pending.start_time
                )
            raise
        except BookingError:
            conversation.pending = None
            raise
        except DATABASE_ERRORS:
            # The save may or may not have worked. Look before telling the patient anything.
            pending.result_unknown = True
            saved = await self._was_saved(pending)
            if not saved:
                sentence = "result_unknown" if saved is None else "not_saved"
                return self._report_problem(conversation, pending, sentence)
        return self._complete(conversation, pending)

    async def _save(
        self, session: AsyncSession, pending: PendingAction, by: service.Actor
    ) -> Appointment:
        now = self._clock()
        if pending.kind == ActionKind.BOOK:
            return await service.book_appointment(
                session,
                appointment_id=pending.appointment_id,
                doctor_id=pending.doctor_id,
                patient_name=pending.patient_name,
                patient_phone=pending.phone,
                start_time=pending.start_time,
                by=by,
                now=now,
            )
        if pending.kind == ActionKind.RESCHEDULE:
            return await service.reschedule_appointment(
                session,
                appointment_id=pending.appointment_id,
                patient_phone=pending.phone,
                new_start_time=pending.start_time,
                by=by,
                now=now,
            )
        return await service.cancel_appointment(
            session,
            appointment_id=pending.appointment_id,
            patient_phone=pending.phone,
            by=by,
            now=now,
        )

    async def _was_saved(self, pending: PendingAction) -> bool | None:
        """Check the database for the change. None means we still cannot tell."""
        try:
            appointment = await self._look_up(
                lambda session: service.get_appointment(
                    session, pending.appointment_id, pending.phone
                )
            )
        except DATABASE_ERRORS:
            return None
        if appointment is None:
            return False
        if pending.kind == ActionKind.CANCEL:
            return appointment.status == AppointmentStatus.CANCELLED
        return (
            appointment.status == AppointmentStatus.BOOKED
            and appointment.start_time == pending.start_time
        )

    def _complete(self, conversation: Conversation, pending: PendingAction) -> ToolOutcome:
        conversation.pending = None
        conversation.found = {}  # These details are now out of date.
        conversation.last_completed = pending.kind
        conversation.completed_at = conversation.patient_messages
        conversation.requested_dates = conversation.offered_dates = frozenset()
        return ToolOutcome(
            {"status": "saved", "action": pending.kind},
            Reply(_say_action("done", pending, conversation.language), must_hear=True),
        )

    def _report_problem(
        self, conversation: Conversation, pending: PendingAction, sentence: str
    ) -> ToolOutcome:
        """Keep the action, and ask the patient before trying again."""
        pending.prepared_at = conversation.patient_messages
        pending.read_back_at = None
        text = say(sentence, conversation.language)
        return ToolOutcome({"error": sentence}, Reply(text, asks_about=pending, must_hear=True))

    async def _settle_unknown_result(self, conversation: Conversation) -> ToolOutcome | None:
        """Before replacing an action with an unknown result, find out what happened to it."""
        pending = conversation.pending
        if pending is None or not pending.result_unknown:
            return None
        saved = await self._was_saved(pending)
        if saved is None:
            return self._report_problem(conversation, pending, "result_unknown")
        if saved:
            return self._complete(conversation, pending)
        conversation.pending = None
        return None

    async def _discard(self, conversation: Conversation, _: NoArgs) -> ToolOutcome:
        if blocked := await self._settle_unknown_result(conversation):
            return blocked
        conversation.pending = None
        return ToolOutcome({"status": "discarded", "saved": False})

    async def _explain_slot_error(
        self, conversation: Conversation, error: BookingError, doctor_id: int, wanted: datetime
    ) -> ToolOutcome:
        """Add the closest free slots on the same date, so the agent can offer them."""
        result: Result = {"error": error.code, "message": error.message}
        try:
            slots = await self._look_up(
                lambda session: service.get_free_slots(
                    session, doctor_id, wanted.date(), now=self._clock()
                )
            )
            _, hours = await self.load_clinic()
        except (BookingError, *DATABASE_ERRORS):
            return ToolOutcome(result)
        closest = sorted(slots, key=lambda slot: abs(slot - wanted))[:MAX_SLOTS]
        result["date"] = say_date(wanted)
        result["other_free_slots_on_this_date"] = [f"{slot:%H:%M}" for slot in sorted(closest)]
        if not slots:
            _note_unavailable(conversation, wanted.date())
            result["next_step"] = (
                "First say that this date is not available, and ask if another date is fine."
            )
            result["doctor_working_hours"] = _describe_hours(hours.get(doctor_id, []))
        return ToolOutcome(result)


def _actor(conversation: Conversation) -> service.Actor:
    spoken = conversation.spoken
    return service.Actor(AppointmentSource.VOICE if spoken else AppointmentSource.CHAT)


def _note_unavailable(conversation: Conversation, day: date) -> None:
    """If we did not recognise the patient's date, the date the model looked up stands for it."""
    if not conversation.requested_dates:
        conversation.requested_dates = frozenset({day})


def _clinic_time(on_date: date, clock_time: str) -> datetime:
    return datetime.combine(on_date, datetime.strptime(clock_time, "%H:%M").time(), CLINIC_TIMEZONE)


def _check_phone(conversation: Conversation, raw_phone: str) -> str:
    """Accept only a valid number that the patient really sent, not one the model made up."""
    phone = normalize_phone(raw_phone)
    sent = "".join(
        str(int(char))
        for message in conversation.messages
        if message["role"] == "user"
        for char in message["content"]
        if char.isdecimal()
    )
    if phone[-10:] not in sent:
        raise InvalidPhoneNumber
    return phone


def _change(kind: ActionKind, found: FoundAppointment, *, start_time: datetime) -> PendingAction:
    return PendingAction(
        kind=kind,
        appointment_id=found.id,
        doctor_id=found.doctor_id,
        doctor_name=found.doctor_name,
        patient_name=found.patient_name,
        phone=found.phone,
        start_time=start_time,
    )


def _unknown_appointment_number() -> ToolOutcome:
    return ToolOutcome(
        {
            "error": "unknown_appointment_number",
            "message": "Ask for the phone number, then call find_appointments.",
        }
    )


def _say_action(prefix: str, pending: PendingAction, language: Language) -> str:
    return say(
        f"{prefix}_{pending.kind}",
        language,
        patient=pending.patient_name,
        doctor=pending.doctor_name,
        when=say_datetime(pending.start_time, language),
        phone=say_phone(pending.phone),
    )


def _describe_hours(periods: list[Any]) -> dict[str, list[str]]:
    """For example {"Monday": ["09:00-13:00", "14:00-17:00"]}."""
    monday = date(2024, 1, 1)
    hours: dict[str, list[str]] = {}
    for period in periods:
        weekday = f"{monday.replace(day=1 + period.weekday):%A}"
        hours.setdefault(weekday, []).append(f"{period.start_time:%H:%M}-{period.end_time:%H:%M}")
    return hours


def _next_working_dates(periods: list[Any], now: datetime) -> list[str]:
    """The next 3 working dates after today, so the model does not work out dates itself."""
    today = now.astimezone(CLINIC_TIMEZONE).date()
    weekdays = {period.weekday for period in periods}
    days = (today + timedelta(days=offset) for offset in range(1, 15))
    return [say_date(day) for day in days if day.weekday() in weekdays][:3]
