"""The text chat endpoint and its in-memory sessions."""

import logging
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.agent.conversation import Conversation
from app.agent.receptionist import Receptionist, ReceptionistUnavailable
from app.config import get_settings
from app.database import open_read_session, open_session
from app.llm.sarvam import SarvamLLM

logger = logging.getLogger(__name__)
router = APIRouter()

MAX_MESSAGE_LENGTH = 500
MAX_MESSAGES_PER_SESSION = 50
MAX_SESSIONS = 500
SESSION_LIFETIME_SECONDS = 30 * 60


class ChatError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message


@dataclass
class ChatSession:
    id: str
    last_used: float
    busy: bool = False
    conversation: Conversation = field(default_factory=Conversation)


class SessionStore:
    """Chats kept in memory. They are lost on restart, and expire when unused."""

    def __init__(
        self,
        *,
        max_sessions: int = MAX_SESSIONS,
        lifetime_seconds: float = SESSION_LIFETIME_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._sessions: dict[str, ChatSession] = {}
        self._max_sessions = max_sessions
        self._lifetime = lifetime_seconds
        self._clock = clock

    def open(self, session_id: str | None) -> ChatSession:
        """Find a chat, or start one if there is no ID. The server always chooses the ID."""
        self._remove_expired()
        if session_id is None:
            if len(self._sessions) >= self._max_sessions:
                raise ChatError(503, "too_many_chats", "We are very busy. Please try again later.")
            session = ChatSession(id=secrets.token_urlsafe(32), last_used=self._clock())
            self._sessions[session.id] = session
            return session
        session = self._sessions.get(session_id)
        if session is None:
            raise ChatError(404, "chat_expired", "This chat has ended. Please start a new chat.")
        return session

    def touch(self, session: ChatSession) -> None:
        session.last_used = self._clock()

    def _remove_expired(self) -> None:
        oldest_allowed = self._clock() - self._lifetime
        self._sessions = {
            key: session
            for key, session in self._sessions.items()
            if session.busy or session.last_used > oldest_allowed
        }


@lru_cache
def get_llm() -> SarvamLLM:
    settings = get_settings()
    return SarvamLLM(settings.sarvam_api_key.get_secret_value(), settings.sarvam_model)


@lru_cache
def get_receptionist() -> Receptionist:
    return Receptionist(get_llm(), open_session, open_read_session=open_read_session)


@lru_cache
def get_session_store() -> SessionStore:
    return SessionStore()


async def close_llm() -> None:
    if get_receptionist.cache_info().currsize:
        await get_receptionist().finish_saves()
    if get_llm.cache_info().currsize:
        await get_llm().close()
        get_llm.cache_clear()
        get_receptionist.cache_clear()


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_LENGTH, pattern=r"\S")
    session_id: str | None = Field(None, max_length=100)


class ChatOut(BaseModel):
    session_id: str
    reply: str


@router.post("/chat", response_model=ChatOut)
async def chat(
    body: ChatIn,
    receptionist: Annotated[Receptionist, Depends(get_receptionist)],
    store: Annotated[SessionStore, Depends(get_session_store)],
):
    try:
        session = store.open(body.session_id)
        # There is no await between this check and setting busy, so two requests cannot both pass.
        if session.busy:
            raise ChatError(409, "still_replying", "Please wait for the reply to your message.")
        if session.conversation.patient_messages >= MAX_MESSAGES_PER_SESSION:
            raise ChatError(409, "chat_too_long", "This chat is too long. Please start a new chat.")
    except ChatError as error:
        return _error_response(error.status, error.code, error.message, body.session_id)

    session.busy = True
    started = time.perf_counter()
    outcome = "error"
    try:
        reply = await receptionist.reply(session.conversation, body.message.strip())
        outcome = "ok"
        return ChatOut(session_id=session.id, reply=reply)
    except ReceptionistUnavailable as error:
        outcome = error.code
        return _error_response(503, error.code, error.message, session.id)
    finally:
        session.busy = False
        store.touch(session)
        logger.info("chat outcome=%s ms=%d", outcome, (time.perf_counter() - started) * 1000)


def _error_response(status: int, code: str, message: str, session_id: str | None) -> JSONResponse:
    return JSONResponse(
        status_code=status, content={"error": code, "message": message, "session_id": session_id}
    )
