"""The endpoint that starts a voice call. Audio then flows over WebRTC, not HTTP."""

import logging
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.agent.receptionist import Receptionist
from app.config import get_settings
from app.database import open_read_session, open_session
from app.llm.sarvam import SarvamLLM
from app.patients import pins
from app.patients.access import client_ip
from app.staff.access import check_same_site
from app.voice import limits
from app.voice.call import CallManager, TooManyCalls, make_sarvam_services

logger = logging.getLogger(__name__)
router = APIRouter()


@lru_cache
def get_llm() -> SarvamLLM:
    settings = get_settings()
    return SarvamLLM(settings.sarvam_api_key.get_secret_value(), settings.sarvam_model)


@lru_cache
def get_receptionist() -> Receptionist:
    return Receptionist(get_llm(), open_session, open_read_session=open_read_session)


@lru_cache
def get_call_manager() -> CallManager:
    settings = get_settings()
    return CallManager(
        get_receptionist(), lambda: make_sarvam_services(settings), settings.voice_max_calls
    )


async def close_calls() -> None:
    """End the calls, let running saves finish, and close the model's connection."""
    if get_call_manager.cache_info().currsize:
        await get_call_manager().close()
        get_call_manager.cache_clear()
    if get_receptionist.cache_info().currsize:
        await get_receptionist().finish_saves()
        get_receptionist.cache_clear()
    if get_llm.cache_info().currsize:
        await get_llm().close()
        get_llm.cache_clear()


class CallIn(BaseModel):
    sdp: str = Field(min_length=1, max_length=50_000, description="The browser's WebRTC offer")


class CallOut(BaseModel):
    sdp: str


@router.post("/voice/calls", response_model=CallOut, dependencies=[Depends(check_same_site)])
async def start_call(
    body: CallIn,
    request: Request,
    calls: Annotated[CallManager, Depends(get_call_manager)],
):
    """Open to everyone. The PIN is checked during the call, before anything is shown or saved."""
    settings = get_settings()
    missing = [
        name
        for name, is_set in {
            "SARVAM_API_KEY": bool(settings.sarvam_api_key.get_secret_value()),
            "PIN_SECRET": pins.is_configured(),
        }.items()
        if not is_set
    ]
    if missing:
        logger.error("voice_call outcome=not_configured missing=%s", ",".join(missing))
        return _error(503, "voice_not_configured", "Voice calls are not available right now.")
    if settings.environment == "production" and not calls.full:  # A busy line costs no call
        try:
            async with open_session() as session:
                await limits.count_call(
                    session,
                    client_ip(request),
                    per_visitor=settings.voice_daily_calls_per_visitor,
                    in_total=settings.voice_daily_calls,
                )
        except limits.DailyLimitReached as limit:
            logger.info("voice_call outcome=daily_limit")
            return _error(429, "daily_limit", str(limit))
    try:
        return CallOut(sdp=await calls.start(body.sdp, client_ip(request)))
    except TooManyCalls:
        return _error(503, "too_many_calls", "All lines are busy. Please try again in a minute.")
    except Exception as error:
        logger.warning("voice_call outcome=bad_offer type=%s", type(error).__name__)
        return _error(400, "bad_offer", "The call could not be started.")


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": code, "message": message})
