"""Error codes and their exceptions.

Every error the API returns carries a stable machine-readable `code` so clients
can branch on it without parsing prose.
"""

from __future__ import annotations

from typing import Any


class NightWatchError(Exception):
    """Base class for all API errors."""

    status_code = 400
    code = "error"

    def __init__(self, message: str, details: Any = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details is not None:
            payload["details"] = self.details
        return payload


class BadRequestError(NightWatchError):
    """400 — the envelope or event payload is malformed."""

    status_code = 400
    code = "BAD_REQUEST"


class SessionConflictError(NightWatchError):
    """409 — the session is in a state that forbids this operation."""

    status_code = 409
    code = "SESSION_CONFLICT"


class UnprocessableEventError(NightWatchError):
    """422 — the event is well-formed JSON but cannot be processed."""

    status_code = 422
    code = "UNPROCESSABLE_EVENT"


class NotFoundError(NightWatchError):
    """404 — the referenced resource does not exist."""

    status_code = 404
    code = "NOT_FOUND"


class RuleTranslationError(NightWatchError):
    """422 — the English rule text could not be compiled."""

    status_code = 422
    code = "RULE_TRANSLATION_FAILED"


class LLMUnavailableError(NightWatchError):
    """503 — the LLM could not be reached."""

    status_code = 503
    code = "LLM_UNAVAILABLE"


class LLMResponseError(NightWatchError):
    """502 — the LLM answered with something unusable."""

    status_code = 502
    code = "LLM_INVALID_RESPONSE"
