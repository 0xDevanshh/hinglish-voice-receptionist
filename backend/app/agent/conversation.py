"""What the receptionist remembers during one conversation."""

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum

from app.agent.language import Language
from app.llm.base import Message


class ActionKind(StrEnum):
    BOOK = "book"
    RESCHEDULE = "reschedule"
    CANCEL = "cancel"


@dataclass(frozen=True)
class Patient:
    """Someone who gave the right PIN for this number in this conversation. Set only by code."""

    phone: str = field(repr=False)
    id: int | None = None  # None until a new patient's first booking is saved
    new_pin_hash: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class Place:
    """A hospital, department or doctor from the database."""

    id: int
    name: str


@dataclass(frozen=True)
class Choice:
    """What the patient has chosen for a booking so far. Set only by code, in this order."""

    hospital: Place | None = None
    department: Place | None = None
    doctor: Place | None = None
    # A department they named before the hospital, which decides which one it is.
    wanted_department: str | None = None


@dataclass(frozen=True)
class FoundAppointment:
    """One of the patient's own appointments, looked up in this conversation."""

    id: uuid.UUID
    phone: str
    doctor_id: int
    doctor_name: str
    department_id: int
    department: str
    hospital: str
    patient_name: str
    start_time: datetime


@dataclass
class PendingAction:
    """A change the patient has not confirmed yet. Nothing is saved in the database."""

    kind: ActionKind
    # For a booking, this ID is chosen now. It lets us check whether a save worked, and
    # stops the same pending booking from ever being saved twice.
    appointment_id: uuid.UUID
    doctor_id: int
    doctor_name: str
    department_id: int  # Checked again when saving
    department: str
    hospital: str
    patient_name: str
    phone: str
    start_time: datetime  # The new time, or the time being cancelled
    prepared_at: int = 0  # The patient message number that it was prepared for
    # The patient message number after which the patient heard all the details. None until
    # then, for example while they are being spoken or when the patient interrupts them.
    read_back_at: int | None = None
    # True after a save whose result we could not see, such as a lost connection.
    result_unknown: bool = False


@dataclass
class PinStep:
    """We are waiting for the PIN of this number. Nothing is booked or shown before it is right."""

    phone: str = field(repr=False)
    booking: PendingAction | None = None  # To read back afterwards. None when looking one up.
    kept: str = field(default="", repr=False)  # Digits so far, such as "42" or "42 double"
    checking: bool = False  # All 4 are on the screen, and the patient must say if they are right

    @property
    def digits(self) -> str:
        return "".join(char for char in self.kept if char.isdecimal())


@dataclass(frozen=True)
class SavedBooking:
    """A new booking that is in the database."""

    id: uuid.UUID
    doctor_name: str
    department: str
    hospital: str
    start_time: datetime


@dataclass(frozen=True)
class Reply:
    """Something to tell the patient. It only joins the history once they have heard it."""

    text: str
    asks_about: PendingAction | None = None  # Set when the patient must answer yes or no
    offers: date | None = None  # Another date that the patient may agree to
    repeats_result: bool = False  # Not needed if the result itself is about to be said again
    must_hear: bool = False  # The result of a save: never skip it
    error: str | None = None  # Set when the model could not answer


@dataclass
class Conversation:
    # Every tool is limited to this patient. None until a PIN was right.
    patient: Patient | None = None
    pin_step: PinStep | None = None
    caller_ip: str = "unknown"  # For limiting wrong PINs
    messages: list[Message] = field(default_factory=list)
    patient_messages: int = 0
    language: Language = Language.HINGLISH
    choice: Choice = Choice()  # For the next booking
    # Names the patient said before this message no longer count, because they changed their mind
    # or finished a booking. It is a position in `said_by_patient`.
    names_from: int = 0
    found: dict[int, FoundAppointment] = field(default_factory=dict)
    pending: PendingAction | None = None
    # Filled only after a save has worked. Whoever shows them to the patient empties the list.
    new_bookings: list[SavedBooking] = field(default_factory=list)
    last_completed: ActionKind | None = None
    # The patient message number of the last save, or of a repeated "confirm" right after it.
    completed_at: int = -1
    # The dates the patient asked for or agreed to. An action for any other date needs their
    # agreement first. Empty means that they have not named a date.
    requested_dates: frozenset[date] = frozenset()
    # Other dates in our last reply, if the patient heard it all and it said why.
    offered_dates: frozenset[date] = frozenset()
    spoken: bool = False  # A voice call, where replies are read aloud

    @property
    def said_by_patient(self) -> list[str]:
        return [m["content"] for m in self.messages if m["role"] == "user"]

    @property
    def last_patient_message(self) -> str:
        return next(reversed(self.said_by_patient), "")

    @property
    def last_reply(self) -> str:
        """The last thing the patient heard from us."""
        heard = (m["content"] for m in reversed(self.messages) if m["role"] == "assistant")
        return next((text for text in heard if text), "")
