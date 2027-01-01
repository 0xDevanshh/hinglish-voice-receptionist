import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import add_booking_api
from app.chat import close_llm
from app.chat import router as chat_router
from app.config import get_settings
from app.database import close_engine

# Show our own logs (tool names, results and timings) next to the server's.
logging.basicConfig(format="%(levelname)s:     %(message)s")
logging.getLogger("app").setLevel(logging.INFO)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    yield
    await close_llm()
    await close_engine()


app = FastAPI(title="Hinglish Voice Receptionist", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_methods=["GET", "POST"],
)
add_booking_api(app)
app.include_router(chat_router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
