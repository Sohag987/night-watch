"""Night Watch real-time fraud-rule engine FastAPI entrypoint."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

load_dotenv()

from app.sequencer import NightWatchSequencer
from app.validator import ValidationError, validate_event

sequencer = NightWatchSequencer()


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    sequencer.clear()
    yield
    sequencer.clear()


app = FastAPI(title="Night Watch", version="0.3.0", lifespan=lifespan)


@app.api_route("/", methods=["GET", "HEAD"])
async def root() -> dict[str, str]:
    return {"team": "Ctrl-Z Warriors"}


@app.api_route("/health", methods=["GET", "HEAD"])
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/decide")
async def decide(request: Request) -> JSONResponse:
    raw_body = await request.body()
    try:
        event = validate_event(raw_body, sequencer.get_known_sessions())
    except ValidationError as exc:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": exc.error_code},
        )

    status_code, body = await sequencer.handle_event(event)
    return JSONResponse(status_code=status_code, content=body)
