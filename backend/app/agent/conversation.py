"""What the receptionist remembers during one chat or call."""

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
class FoundAppointment:
    """An appointment that a phone lookup returned in this conversation."""

    id: uuid.UUID
    phone: str
    doctor_id: int
    doctor_name: str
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
    patient_name: str
    phone: str
    start_time: datetime  # The new time, or the time being cancelled
    prepared_at: int = 0  # The patient message number that it was prepared for
    # The patient message number after which the patient heard all the details. None until
    # then, for example while they are being spoken or when the patient interrupts them.
    read_back_at: int | None = None
    # True after a save whose result we could not see, such as a lost connection.
    result_unknown: bool = False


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
    messages: list[Message] = field(default_factory=list)
    patient_messages: int = 0
    language: Language = Language.HINGLISH
    found: dict[int, FoundAppointment] = field(default_factory=dict)
    pending: PendingAction | None = None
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
    def last_patient_message(self) -> str:
        patient = (m["content"] for m in reversed(self.messages) if m["role"] == "user")
        return next(patient, "")
