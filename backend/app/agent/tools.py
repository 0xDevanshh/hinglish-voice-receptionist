"""The tools the model can call. Every tool uses the booking service.

Only `confirm_pending_action` changes the database, and only after the patient has sent a
new message since the details were read back. That rule is checked here, not in the prompt.
"""

import asyncio
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.conversation import (
    ActionKind,
    Choice,
    Conversation,
    FoundAppointment,
    Patient,
    PendingAction,
    PinStep,
    Place,
    Reply,
    SavedBooking,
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
from app.agent.names import find_name, was_chosen
from app.booking import service
from app.booking.errors import (
    AppointmentNotActive,
    AppointmentNotFound,
    BookingError,
    InvalidPhoneNumber,
    OutsideSchedule,
    PastTime,
    PatientAlreadyExists,
    SlotUnavailable,
)
from app.booking.service import CLINIC_TIMEZONE
from app.booking.validation import normalize_name, normalize_phone
from app.database import DatabaseNotConfigured
from app.models import (
    Appointment,
    AppointmentSource,
    AppointmentStatus,
    Department,
    Doctor,
    DoctorSchedule,
)
from app.timing import milliseconds_since, record_database

logger = logging.getLogger(__name__)

MAX_SLOTS = 3
MAX_APPOINTMENTS = 5
MAX_NAMES = 3  # Doctors in one spoken list
LOOKUP_TIMEOUT_SECONDS = 6
LOOKUP_ATTEMPTS = 2
SAVE_TIMEOUT_SECONDS = 10
DOCTORS_CACHE_SECONDS = 60
DATABASE_ERRORS = (SQLAlchemyError, DatabaseNotConfigured, OSError, TimeoutError)

SessionFactory = Callable[[], AsyncSession]
Result = dict[str, Any]


@dataclass(frozen=True)
class Clinic:
    departments: list[Department]
    doctors: list[Doctor]
    hours: dict[int, list[DoctorSchedule]]


@dataclass(frozen=True)
class ToolOutcome:
    result: Result  # For the model
    reply: Reply | None = None  # If set, code answers the patient and the turn ends


# Arguments. Pydantic both describes them to the model and validates what it sends.

ClockTime = Annotated[
    str, Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$", description="24-hour HH:MM")
]
NameArg = Annotated[str | None, Field(max_length=100)]
DateArg = Annotated[date, Field(description="YYYY-MM-DD")]
AppointmentNumber = Annotated[int, Field(description="Number from find_appointments")]


PhoneArg = Annotated[str, Field(max_length=30, description="As the caller said it")]


class NoArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ChooseDoctorArgs(NoArgs):
    hospital: NameArg = Field(None, description="Only if the patient named or picked one")
    department: NameArg = Field(None, description="Only if the patient named or picked one")
    doctor: NameArg = Field(None, description="Only if the patient named or picked one")


class FreeSlotsArgs(NoArgs):
    date: DateArg
    wanted_time: ClockTime | None = Field(
        None, description="The exact HH:MM the patient asked for, if any"
    )
    after: ClockTime | None = Field(None, description="Only slots at or after this HH:MM")
    before: ClockTime | None = Field(None, description="Only slots before this HH:MM")
    appointment_number: int | None = Field(
        None, description="Only when moving an appointment: its number from find_appointments"
    )


class PrepareBookingArgs(NoArgs):
    date: DateArg
    time: ClockTime
    patient_name: str = Field(max_length=200, description="As the caller said it")
    patient_phone: PhoneArg


class FindAppointmentsArgs(NoArgs):
    patient_phone: PhoneArg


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
            "choose_doctor": (
                ChooseDoctorArgs,
                "Save the hospital, department or doctor that the patient chose for a booking, and "
                "get the names and days to ask about next. Pass every one they have said so far, "
                "in any order. Without arguments, it lists the hospitals.",
                self._choose_doctor,
            ),
            "get_free_slots": (
                FreeSlotsArgs,
                "Get up to 3 free slots for the chosen doctor on a date. Pass wanted_time to check "
                "one time. Use after and before for a part of the day, or to see more slots.",
                self._get_free_slots,
            ),
            "find_appointments": (
                FindAppointmentsArgs,
                "List the upcoming appointments for the caller's mobile number. The system asks "
                "the caller for their PIN first, if it has not yet.",
                self._find_appointments,
            ),
            "prepare_booking": (
                PrepareBookingArgs,
                "Check a new booking with the chosen doctor and read its details back to the "
                "patient. Saves nothing. "
                "The system asks the caller for their PIN first, if it has not yet. "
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
        """Hospitals, doctors and hours. They rarely change, so they are kept for a minute."""
        if self._clinic and time.monotonic() - self._clinic_loaded_at < DOCTORS_CACHE_SECONDS:
            return self._clinic

        async def read(session: AsyncSession) -> Clinic:
            return Clinic(
                await service.list_departments(session),
                await service.list_doctors(session),
                await service.get_weekly_hours(session),
            )

        self._clinic = await self._look_up(read)
        self._clinic_loaded_at = time.monotonic()
        return self._clinic

    # Choosing the hospital, then the department, then the doctor

    async def _choose_doctor(
        self, conversation: Conversation, args: ChooseDoctorArgs
    ) -> ToolOutcome:
        if blocked := await self._settle_unknown_result(conversation):
            return blocked
        clinic = await self.load_clinic()
        problem = self._choose(conversation, args, clinic)
        return ToolOutcome(
            (problem or {}) | _what_is_next(conversation.choice, clinic, self._clock())
        )

    def _choose(
        self, conversation: Conversation, args: ChooseDoctorArgs, clinic: Clinic
    ) -> Result | None:
        """Save each name that is clear. Return the first problem, and keep what came before it."""
        if args.hospital:
            hospitals = _hospitals(clinic)
            found = _pick("hospital", args.hospital, hospitals, conversation)
            if isinstance(found, dict):
                return found
            _set_choice(conversation, hospital=found)

        choice = conversation.choice
        if choice.hospital:
            departments = _departments(clinic, choice.hospital)
            # The patient may have named the department first, and the hospital only now.
            waiting = choice.wanted_department if choice.department is None else None
            if args.department or waiting:
                if args.department:
                    found = _pick("department", args.department, departments, conversation)
                else:
                    same = [d for d in departments if d.name == waiting]
                    found = same[0] if same else {"error": "no_such_department_here"}
                if isinstance(found, dict):
                    return found
                _set_choice(conversation, hospital=choice.hospital, department=found)
        elif args.department:
            # Departments of different hospitals can have the same name, so wait for the hospital.
            names = list(dict.fromkeys(department.name for department in clinic.departments))
            options = [Place(number, name) for number, name in enumerate(names)]
            found = _pick("department", args.department, options, conversation)
            if isinstance(found, dict):
                return found
            conversation.choice = replace(choice, wanted_department=found.name)

        if args.doctor:
            return self._choose_named_doctor(conversation, args.doctor, clinic)
        return None

    def _choose_named_doctor(
        self, conversation: Conversation, said: str, clinic: Clinic
    ) -> Result | None:
        """A doctor can only be chosen inside the chosen hospital and department."""
        choice = conversation.choice

        def fits(doctor: Doctor) -> bool:
            department = doctor.department
            return (
                (choice.hospital is None or department.hospital_id == choice.hospital.id)
                and (choice.department is None or department.id == choice.department.id)
                and choice.wanted_department in (None, department.name)
            )

        here = [doctor for doctor in clinic.doctors if fits(doctor)]
        found = _pick("doctor", said, [_doctor_place(d) for d in here], conversation)
        if isinstance(found, dict):
            if found["error"] == "unknown_name":
                elsewhere = find_name(said, clinic.doctors, lambda d: plain_doctor_name(d.name))
                if doctor := elsewhere.found:
                    return {
                        "error": "doctor_works_elsewhere",
                        "message": f"{plain_doctor_name(doctor.name)} works in "
                        f"{doctor.department.name} at {doctor.department.hospital.name}, not in "
                        "the chosen place. Tell the patient, and ask if they want to change.",
                    }
            return found
        department = next(d.department for d in here if d.id == found.id)
        _set_choice(
            conversation,
            hospital=Place(department.hospital_id, department.hospital.name),
            department=Place(department.id, department.name),
            doctor=found,
        )
        return None

    async def _get_free_slots(self, conversation: Conversation, args: FreeSlotsArgs) -> ToolOutcome:
        if args.appointment_number is not None:
            found = _found(conversation, args.appointment_number)
            if found is None:
                return _unknown_appointment_number()
            doctor_id, department_id = found.doctor_id, found.department_id
        elif doctor := conversation.choice.doctor:
            doctor_id, department_id = doctor.id, conversation.choice.department.id
        else:
            return _no_doctor_chosen()
        slots = await self._look_up(
            lambda session: service.get_free_slots(
                session, doctor_id, args.date, department_id=department_id, now=self._clock()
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
                    "If the patient wants this time, call prepare_booking now, without asking "
                    "first, if you have their name and number. Otherwise ask for what is missing."
                )
            matching.sort(key=lambda slot: abs(slot - wanted))
        result["some_free_slots"] = [f"{slot:%H:%M}" for slot in sorted(matching[:MAX_SLOTS])]
        if len(matching) > MAX_SLOTS:
            result["note"] = "There are more free slots. Other times may be free too."
        if not slots:
            _note_unavailable(conversation, args.date)
            result["note"] = (
                "The doctor is closed or full on this date; choose_doctor shows the working days. "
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
        if blocked := await self._settle_unknown_result(conversation):
            return blocked
        phone = _check_phone(conversation, args.patient_phone)
        patient = _verified(conversation, phone)
        if patient is None:
            return self._ask_for_pin(conversation, PinStep(phone))
        appointments: list[Appointment] = []
        if patient.id is not None:  # Someone new has no bookings yet
            appointments = await self._look_up(
                lambda session: service.find_upcoming_appointments(
                    session, patient.id, now=self._clock()
                )
            )
        # Changes can only be made to appointments found here, so the model cannot make up an ID.
        conversation.found = {
            number: FoundAppointment(
                id=appointment.id,
                phone=patient.phone,
                doctor_id=appointment.doctor_id,
                doctor_name=plain_doctor_name(appointment.doctor.name),
                department_id=appointment.doctor.department_id,
                department=appointment.doctor.department.name,
                hospital=appointment.doctor.department.hospital.name,
                patient_name=appointment.patient_name,
                start_time=appointment.start_time.astimezone(CLINIC_TIMEZONE),
            )
            for number, appointment in enumerate(appointments[:MAX_APPOINTMENTS], start=1)
        }
        result: Result = {}
        if not conversation.found:
            result["note"] = (
                "There are no upcoming appointments with this number and PIN. Only the clinic's "
                "staff can see or change one that was made without a PIN."
            )
        return ToolOutcome(
            result
            | {
                "appointments": [
                    {
                        "appointment_number": number,
                        "doctor": found.doctor_name,
                        "department": found.department,
                        "hospital": found.hospital,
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
        choice = conversation.choice
        if choice.doctor is None:
            return _no_doctor_chosen()
        name = normalize_name(args.patient_name)
        phone = _check_phone(conversation, args.patient_phone)
        start_time = _clinic_time(args.date, args.time)
        try:
            doctor, start_time = await self._look_up(
                lambda session: service.check_slot(
                    session,
                    choice.doctor.id,
                    start_time,
                    department_id=choice.department.id,
                    now=self._clock(),
                )
            )
        except (SlotUnavailable, OutsideSchedule, PastTime) as error:
            conversation.pending = None  # The patient no longer wants the earlier details.
            return await self._explain_slot_error(conversation, error, choice.doctor.id, start_time)
        if question := await self._ask_about_other_date(conversation, doctor, start_time):
            return question
        booking = PendingAction(
            kind=ActionKind.BOOK,
            appointment_id=uuid.uuid4(),
            doctor_id=choice.doctor.id,
            doctor_name=choice.doctor.name,
            department_id=choice.department.id,
            department=choice.department.name,
            hospital=choice.hospital.name,
            patient_name=name,
            phone=phone,
            start_time=start_time,
        )
        if _verified(conversation, phone) is None:
            return self._ask_for_pin(conversation, PinStep(phone, booking))
        return self.read_back(conversation, booking)

    def _ask_for_pin(
        self, conversation: Conversation, step: PinStep, sentence: str | None = None
    ) -> ToolOutcome:
        """From here on, `PinDesk` listens until the PIN is right. Other numbers are forgotten."""
        conversation.patient = conversation.pending = None
        conversation.found = {}
        conversation.pin_step = step
        sentence = sentence or ("ask_pin_book" if step.booking else "ask_pin_find")
        return ToolOutcome(
            {"status": "system_asked_for_pin", "saved": False},
            Reply(say(sentence, conversation.language)),
        )

    async def _prepare_reschedule(
        self, conversation: Conversation, args: PrepareRescheduleArgs
    ) -> ToolOutcome:
        if blocked := await self._settle_unknown_result(conversation):
            return blocked
        found = _found(conversation, args.appointment_number)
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
        return self.read_back(
            conversation, _change(ActionKind.RESCHEDULE, found, start_time=start_time)
        )

    async def _prepare_cancellation(
        self, conversation: Conversation, args: PrepareCancellationArgs
    ) -> ToolOutcome:
        if blocked := await self._settle_unknown_result(conversation):
            return blocked
        found = _found(conversation, args.appointment_number)
        if found is None:
            return _unknown_appointment_number()
        return self.read_back(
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
            hours = (await self.load_clinic()).hours
            if day.weekday() not in {period.weekday for period in hours.get(doctor_id, [])}:
                return "closed"
            slots = await self._look_up(
                lambda session: service.get_free_slots(session, doctor_id, day, now=self._clock())
            )
        except (BookingError, *DATABASE_ERRORS):
            return "different"
        return "different" if slots else "full"

    def read_back(self, conversation: Conversation, pending: PendingAction) -> ToolOutcome:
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
            return self.read_back(conversation, pending)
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
            saved = await self._was_saved(conversation, pending)
            if saved is None:
                return self._report_problem(conversation, pending, "result_unknown")
            if saved:
                return self._complete(conversation, pending)

        try:
            async with asyncio.timeout(SAVE_TIMEOUT_SECONDS), self._open_session() as session:
                saved_as = await self._save(session, pending, conversation)
                conversation.patient = replace(conversation.patient, id=saved_as.patient_id)
        except (SlotUnavailable, AppointmentNotActive, PatientAlreadyExists) as error:
            # After an unknown result, this can mean that our own earlier save worked.
            if pending.result_unknown and await self._was_saved(conversation, pending):
                return self._complete(conversation, pending)
            conversation.pending = None
            if isinstance(error, SlotUnavailable):
                return await self._explain_slot_error(
                    conversation, error, pending.doctor_id, pending.start_time
                )
            if isinstance(error, PatientAlreadyExists):
                # Another call just used this number, so this PIN has not been checked against it.
                return self._ask_for_pin(
                    conversation, PinStep(pending.phone, pending), "ask_pin_again"
                )
            raise
        except BookingError:
            conversation.pending = None
            raise
        except DATABASE_ERRORS:
            # The save may or may not have worked. Look before telling the patient anything.
            pending.result_unknown = True
            saved = await self._was_saved(conversation, pending)
            if not saved:
                sentence = "result_unknown" if saved is None else "not_saved"
                return self._report_problem(conversation, pending, sentence)
        return self._complete(conversation, pending)

    async def _save(
        self, session: AsyncSession, pending: PendingAction, conversation: Conversation
    ) -> Appointment:
        now, by = self._clock(), _actor(conversation)
        patient = _verified(conversation, pending.phone)
        if patient is None:
            raise AppointmentNotFound
        if pending.kind == ActionKind.BOOK:
            return await service.book_appointment(
                session,
                appointment_id=pending.appointment_id,
                doctor_id=pending.doctor_id,
                department_id=pending.department_id,
                patient_name=pending.patient_name,
                patient_phone=pending.phone,
                start_time=pending.start_time,
                by=by,
                patient=service.NewPatient(patient.new_pin_hash)
                if patient.id is None
                else patient.id,
                now=now,
            )
        if pending.kind == ActionKind.RESCHEDULE:
            return await service.reschedule_appointment(
                session,
                appointment_id=pending.appointment_id,
                owner=patient.id,
                new_start_time=pending.start_time,
                by=by,
                now=now,
            )
        return await service.cancel_appointment(
            session,
            appointment_id=pending.appointment_id,
            owner=patient.id,
            by=by,
            now=now,
        )

    async def _was_saved(self, conversation: Conversation, pending: PendingAction) -> bool | None:
        """Check the database for the change. None means we still cannot tell."""
        try:
            appointment = await self._look_up(
                lambda session: service.get_appointment(
                    session, pending.appointment_id, conversation.patient.phone
                )
            )
        except DATABASE_ERRORS:
            return None
        if appointment is None:
            return False
        conversation.patient = replace(conversation.patient, id=appointment.patient_id)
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
        if pending.kind == ActionKind.BOOK:
            conversation.new_bookings.append(
                SavedBooking(
                    pending.appointment_id,
                    pending.doctor_name,
                    pending.department,
                    pending.hospital,
                    pending.start_time,
                )
            )
            conversation.choice = Choice()  # Another booking may be somewhere else.
            conversation.names_from = len(conversation.said_by_patient)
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
        saved = await self._was_saved(conversation, pending)
        if saved is None:
            return self._report_problem(conversation, pending, "result_unknown")
        if saved:
            return self._complete(conversation, pending)
        conversation.pending = None
        return None

    async def _discard(self, conversation: Conversation, _: NoArgs) -> ToolOutcome:
        if blocked := await self._settle_unknown_result(conversation):
            return blocked
        conversation.pending = conversation.pin_step = None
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
            hours = (await self.load_clinic()).hours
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


def _verified(conversation: Conversation, phone: str) -> Patient | None:
    """The patient, if the right PIN was given for exactly this number."""
    patient = conversation.patient
    return patient if patient and patient.phone == phone else None


def _found(conversation: Conversation, number: int) -> FoundAppointment | None:
    """Only appointments of the patient whose PIN was checked can be changed."""
    found = conversation.found.get(number)
    return found if found and _verified(conversation, found.phone) else None


def _check_phone(conversation: Conversation, raw_phone: str) -> str:
    """Accept only a number that the patient really said, never a made-up one."""
    phone = normalize_phone(raw_phone)
    if _verified(conversation, phone):
        return phone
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
        department_id=found.department_id,
        department=found.department,
        hospital=found.hospital,
        patient_name=found.patient_name,
        phone=found.phone,
        start_time=start_time,
    )


def _unknown_appointment_number() -> ToolOutcome:
    return ToolOutcome(
        {
            "error": "unknown_appointment_number",
            "message": "Call find_appointments first, and use a number from its result.",
        }
    )


def _pick(kind: str, said: str, options: list[Place], conversation: Conversation) -> Place | Result:
    """Find the option that the patient chose, or say why it is not clear. Never guess."""
    match = find_name(said, options, lambda place: place.name)
    if match.found is None and match.close:
        names = [place.name for place in match.close[:MAX_NAMES]]
        return {
            "error": "unclear_name",
            "message": f"More than one {kind} sounds like this: {', '.join(names)}. Ask which one.",
        }
    if match.found is None:
        return {
            "error": "unknown_name",
            "message": f"There is no {kind} with this name here. Say that, and ask which one they "
            "want.",
        }
    choice = conversation.choice
    if match.found in (choice.hospital, choice.department, choice.doctor):
        return match.found  # Already chosen
    names = [place.name for place in options]
    said_by_patient = conversation.said_by_patient[conversation.names_from :]
    if not was_chosen(match.found.name, names, said_by_patient, conversation.last_reply):
        return {
            "error": "patient_has_not_chosen",
            "message": f"The patient has not clearly named this {kind}. Do not choose for them: "
            "ask which one they want.",
        }
    return match.found


def _set_choice(
    conversation: Conversation,
    *,
    hospital: Place,
    department: Place | None = None,
    doctor: Place | None = None,
) -> None:
    """Change the choice. A different one clears the later choices and any prepared action."""
    old = conversation.choice
    if doctor is None and hospital == old.hospital and department in (None, old.department):
        return  # Nothing new, so keep the later choices.
    wanted = old.wanted_department if old.hospital is None and department is None else None
    new = Choice(hospital, department, doctor, wanted)
    if new == old:
        return
    conversation.choice = new
    changed_hospital = old.hospital not in (None, hospital)
    changed_department = department is not None and old.department not in (None, department)
    if changed_hospital or changed_department:
        conversation.names_from = len(conversation.said_by_patient) - 1
    conversation.pending = None
    if conversation.pin_step and conversation.pin_step.booking:
        conversation.pin_step = None


def _hospitals(clinic: Clinic) -> list[Place]:
    places = (Place(d.hospital_id, d.hospital.name) for d in clinic.departments)
    return list(dict.fromkeys(places))


def _departments(clinic: Clinic, hospital: Place) -> list[Place]:
    return [Place(d.id, d.name) for d in clinic.departments if d.hospital_id == hospital.id]


def _doctor_place(doctor: Doctor) -> Place:
    return Place(doctor.id, plain_doctor_name(doctor.name))


def _what_is_next(choice: Choice, clinic: Clinic, now: datetime) -> Result:
    """What is chosen, the one thing to ask for next, and the names or days to say."""
    chosen = {
        "hospital": choice.hospital,
        "department": choice.department,
        "doctor": choice.doctor,
    }
    result: Result = {"chosen": {kind: place.name for kind, place in chosen.items() if place}}
    if choice.hospital is None:
        if choice.wanted_department:
            result["chosen"]["department"] = choice.wanted_department
        return result | {
            "ask_for": "hospital",
            "hospitals": [place.name for place in _hospitals(clinic)],
        }
    if choice.department is None:
        names = [place.name for place in _departments(clinic, choice.hospital)]
        return result | {"ask_for": "department", "departments": names}
    if choice.doctor is None:
        doctors = [d for d in clinic.doctors if d.department_id == choice.department.id]
        result |= {
            "ask_for": "doctor",
            "doctors": [
                {
                    "name": plain_doctor_name(doctor.name),
                    "speciality": doctor.speciality,
                    "working_days": list(_describe_hours(clinic.hours.get(doctor.id, []))),
                }
                for doctor in doctors[:MAX_NAMES]
            ],
        }
        if len(doctors) > MAX_NAMES:
            others = [plain_doctor_name(doctor.name) for doctor in doctors[MAX_NAMES:]]
            result["more_doctors_if_asked"] = others
        return result
    hours = clinic.hours.get(choice.doctor.id, [])
    return result | {
        "ask_for": "day and time, if the patient has not said them",
        "working_hours": _describe_hours(hours),
        "next_working_dates_after_today": _next_working_dates(hours, now),
        "note": "Working hours are not free slots. Before you offer or suggest any time, call "
        "get_free_slots.",
    }


def _no_doctor_chosen() -> ToolOutcome:
    return ToolOutcome(
        {
            "error": "no_doctor_chosen",
            "message": "Call choose_doctor first, with what the patient has said.",
        }
    )


def _say_action(prefix: str, pending: PendingAction, language: Language) -> str:
    return say(
        f"{prefix}_{pending.kind}",
        language,
        patient=pending.patient_name,
        doctor=pending.doctor_name,
        department=pending.department,
        hospital=pending.hospital,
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
