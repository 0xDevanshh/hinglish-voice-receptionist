"""What the receptionist remembers during one chat or call."""

import uuid
from dataclasses import dataclass, field
from datetime import datetime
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
    # The patient message number that we answered with the details.
    read_back_at: int | None = None
    # True after a save whose result we could not see, such as a lost connection.
    result_unknown: bool = False


@dataclass
class Conversation:
    messages: list[Message] = field(default_factory=list)
    patient_messages: int = 0
    language: Language = Language.HINGLISH
    found: dict[int, FoundAppointment] = field(default_factory=dict)
    pending: PendingAction | None = None
    last_completed: ActionKind | None = None
