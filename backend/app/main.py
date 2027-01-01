from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import add_booking_api
from app.config import get_settings
from app.database import close_engine


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await close_engine()


app = FastAPI(title="Hinglish Voice Receptionist", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_methods=["GET"],
)
add_booking_api(app)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
