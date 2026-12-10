"""The FastAPI application: wires routes, startup and error handlers.

No business logic lives here.
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api import decide, health
from app.config import APP_TITLE, APP_VERSION
from app.errors import NightWatchError

app = FastAPI(
    title=APP_TITLE,
    version=APP_VERSION,
    description=(
        "Night Watch — a rule-driven decision service for a night of "
        "transaction events."
    ),
)

app.include_router(health.router)
app.include_router(decide.router)


@app.on_event("startup")
def on_startup() -> None:
    """Prepare the service for the night."""
    from app.state.registry import registry

    registry.clear()


@app.exception_handler(NightWatchError)
async def night_watch_error_handler(request: Request, exc: NightWatchError) -> JSONResponse:
    """Render every domain error with its stable code."""
    return JSONResponse(status_code=exc.status_code, content=exc.to_payload())
