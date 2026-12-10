"""GET /health — liveness probe."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    """The health payload."""

    status: str = "ok"
    service: str = "night-watch"
    version: str = "0.1.0"


@router.get("/health", response_model=HealthResponse, status_code=200)
def health() -> HealthResponse:
    """Report that the service is up."""
    return HealthResponse()
