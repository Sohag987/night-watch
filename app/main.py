"""Night Watch real-time fraud-rule engine FastAPI entrypoint."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.validator import ValidationError, validate_event

# Temporary Step 1 in-memory session -> account_ids store
known_sessions: dict[str, set[str]] = {}


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    known_sessions.clear()
    yield
    known_sessions.clear()


app = FastAPI(title="Night Watch", version="0.1.0", lifespan=lifespan)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/decide")
async def decide(request: Request) -> JSONResponse:
    raw_body = await request.body()
    try:
        event = validate_event(raw_body, known_sessions)
    except ValidationError as exc:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": exc.error_code},
        )

    if event["type"] == "SESSION_START":
        known_sessions[event["session_id"]] = {
            acc["account_id"] for acc in event["config"]["accounts"]
        }

    return JSONResponse(
        status_code=200,
        content={
            "decision": "ACK",
            "reason_codes": ["NONE"],
            "matched_rules": [],
            "actions": [],
        },
    )
