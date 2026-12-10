"""Duplicate detection: same seq + same payload returns the cached answer."""

from __future__ import annotations

import hashlib
import json
from typing import Any


def fingerprint(payload: dict[str, Any]) -> str:
    """A stable hash of a payload, used to compare duplicate events."""
    canonical = json.dumps(payload, sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class DedupCache:
    """Caches the response produced for each `seq` of a session."""

    def __init__(self) -> None:
        self._fingerprints: dict[int, str] = {}
        self._responses: dict[int, Any] = {}

    def seen(self, seq: int, payload: dict[str, Any]) -> bool:
        """True when this seq was already processed with the same payload."""
        return self._fingerprints.get(seq) == fingerprint(payload)

    def conflicting(self, seq: int, payload: dict[str, Any]) -> bool:
        """True when the seq was seen before but with a different payload."""
        stored = self._fingerprints.get(seq)
        return stored is not None and stored != fingerprint(payload)

    def store(self, seq: int, payload: dict[str, Any], response: Any) -> None:
        """Record the response produced for `seq`."""
        self._fingerprints[seq] = fingerprint(payload)
        self._responses[seq] = response

    def get(self, seq: int) -> Any:
        """The cached response for `seq`, or None."""
        return self._responses.get(seq)

    def clear(self) -> None:
        """Drop everything."""
        self._fingerprints.clear()
        self._responses.clear()
