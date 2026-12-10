"""The Gemini client used to compile rulesets and reason over a night's history.

Every call is made with a JSON schema so the model answers with a shape the
rest of the service can trust. The client is deliberately thin: it configures
the SDK, sends the request, and returns parsed JSON. Every failure mode is
turned into a `NightWatchError` so the API can answer with a stable code.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from dotenv import load_dotenv

from app.errors import LLMUnavailableError, LLMResponseError

load_dotenv()

logger = logging.getLogger(__name__)

#: Model used for rule compilation and history reasoning.
DEFAULT_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

#: How long a single LLM call may take, in seconds.
REQUEST_TIMEOUT_SECONDS = float(os.getenv("GEMINI_TIMEOUT_SECONDS", "60"))

#: Retries for a transient failure (429, 503) before giving up.
MAX_RETRIES = int(os.getenv("GEMINI_MAX_RETRIES", "3"))


class GeminiClient:
    """A thin wrapper over the Gemini API that always answers with JSON."""

    def __init__(
        self,
        model: str | None = None,
        api_key: str | None = None,
        timeout_seconds: float | None = None,
    ) -> None:
        self.model = model or DEFAULT_MODEL
        self.api_key = api_key or os.getenv("GEMINI_API_KEY", "")
        self.timeout_seconds = timeout_seconds or REQUEST_TIMEOUT_SECONDS
        self._client: Any = None

    @property
    def available(self) -> bool:
        """True when an API key is configured."""
        return bool(self.api_key)

    def _ensure_client(self) -> Any:
        """Build the SDK client on first use."""
        if self._client is not None:
            return self._client
        if not self.api_key:
            raise LLMUnavailableError(
                "GEMINI_API_KEY is not set; the LLM cannot be reached"
            )
        try:
            from google import genai
        except ImportError as exc:  # pragma: no cover - dependency missing
            raise LLMUnavailableError(
                "The google-genai package is not installed"
            ) from exc

        self._client = genai.Client(api_key=self.api_key)
        return self._client

    def generate_json(
        self,
        prompt: str,
        schema: dict[str, Any],
        system_instruction: str | None = None,
    ) -> dict[str, Any]:
        """Send `prompt` and return the model's JSON answer.

        Raises `LLMUnavailableError` when the API cannot be reached and
        `LLMResponseError` when the answer is not the JSON we asked for.
        """
        from google.genai import types

        client = self._ensure_client()
        config_kwargs: dict[str, Any] = {
            "response_mime_type": "application/json",
            "response_schema": schema,
            "temperature": 0,
            "http_options": {"timeout": int(self.timeout_seconds * 1000)},
        }
        if system_instruction:
            config_kwargs["system_instruction"] = system_instruction

        config = types.GenerateContentConfig(**config_kwargs)
        last_error: Exception | None = None

        for attempt in range(MAX_RETRIES):
            try:
                response = client.models.generate_content(
                    model=self.model,
                    contents=prompt,
                    config=config,
                )
                return self._parse(response)
            except LLMResponseError:
                raise
            except Exception as exc:  # network, quota, model errors
                last_error = exc
                logger.warning(
                    "Gemini call failed on attempt %s/%s: %s",
                    attempt + 1,
                    MAX_RETRIES,
                    exc,
                )
                if attempt + 1 >= MAX_RETRIES:
                    break

        raise LLMUnavailableError(
            f"The Gemini API call failed after {MAX_RETRIES} attempts: {last_error}"
        )

    @staticmethod
    def _parse(response: Any) -> dict[str, Any]:
        """Read the JSON body out of a Gemini response."""
        text = getattr(response, "text", None)
        if not text:
            raise LLMResponseError("The model returned an empty response")
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            raise LLMResponseError(
                f"The model returned something that is not JSON: {text[:400]!r}"
            ) from exc
        if not isinstance(parsed, dict):
            raise LLMResponseError(
                f"The model returned a {type(parsed).__name__}, expected an object"
            )
        return parsed


#: The client the service uses.
_client: GeminiClient | None = None


def get_client() -> GeminiClient:
    """The shared Gemini client."""
    global _client
    if _client is None:
        _client = GeminiClient()
    return _client


def reset_client() -> None:
    """Drop the shared client; used by the tests."""
    global _client
    _client = None
