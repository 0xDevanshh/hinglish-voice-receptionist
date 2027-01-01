"""The endpoint that starts a voice call. Audio then flows over WebRTC, not HTTP."""

import logging
from functools import lru_cache
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.chat import get_receptionist
from app.config import get_settings
from app.voice.call import CallManager, TooManyCalls, make_sarvam_services

logger = logging.getLogger(__name__)
router = APIRouter()


@lru_cache
def get_call_manager() -> CallManager:
    settings = get_settings()
    return CallManager(
        get_receptionist(), lambda: make_sarvam_services(settings), settings.voice_max_calls
    )


async def close_calls() -> None:
    if get_call_manager.cache_info().currsize:
        await get_call_manager().close()
        get_call_manager.cache_clear()


class CallIn(BaseModel):
    sdp: str = Field(min_length=1, max_length=50_000, description="The browser's WebRTC offer")


class CallOut(BaseModel):
    sdp: str


@router.post("/voice/calls", response_model=CallOut)
async def start_call(body: CallIn, calls: Annotated[CallManager, Depends(get_call_manager)]):
    if not get_settings().sarvam_api_key.get_secret_value():
        return _error(503, "voice_not_configured", "Voice calls are not available right now.")
    try:
        return CallOut(sdp=await calls.start(body.sdp))
    except TooManyCalls:
        return _error(503, "too_many_calls", "All lines are busy. Please try again in a minute.")
    except Exception as error:
        logger.warning("voice_call outcome=bad_offer type=%s", type(error).__name__)
        return _error(400, "bad_offer", "The call could not be started.")


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": code, "message": message})
