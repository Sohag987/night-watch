"""Shared pytest fixtures."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.state.registry import registry


@pytest.fixture(autouse=True)
def clean_state() -> None:
    """Every test starts with an empty registry."""
    registry.clear()
    yield
    registry.clear()


@pytest.fixture
def client() -> TestClient:
    """A TestClient bound to the application."""
    with TestClient(app) as test_client:
        yield test_client


def make_envelope(
    session_id: str = "night-0",
    seq: int = 0,
    type: str = "TRANSFER",
    ts: str = "2024-03-15T20:00:00+06:00",
    payload: dict | None = None,
) -> dict:
    """Build an envelope payload for tests."""
    return {
        "session_id": session_id,
        "seq": seq,
        "type": type,
        "ts": ts,
        "payload": payload if payload is not None else {},
    }
