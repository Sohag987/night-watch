"""Registry mapping `session_id` to `Session`, with a lock per session."""

from __future__ import annotations

import threading
from typing import Optional

from app.state.session import Session


class SessionRegistry:
    """Holds every live session and guards each one with its own lock."""

    def __init__(self) -> None:
        self._sessions: dict[str, Session] = {}
        self._locks: dict[str, threading.Lock] = {}
        self._registry_lock = threading.Lock()

    def get(self, session_id: str) -> Optional[Session]:
        """The session, or None when it does not exist."""
        return self._sessions.get(session_id)

    def get_or_create(self, session_id: str) -> Session:
        """The session, creating an empty one when it is new."""
        with self._registry_lock:
            session = self._sessions.get(session_id)
            if session is None:
                session = Session(session_id=session_id)
                self._sessions[session_id] = session
                self._locks[session_id] = threading.Lock()
            return session

    def lock_for(self, session_id: str) -> threading.Lock:
        """The lock guarding `session_id`."""
        with self._registry_lock:
            lock = self._locks.get(session_id)
            if lock is None:
                lock = threading.Lock()
                self._locks[session_id] = lock
            return lock

    def remove(self, session_id: str) -> None:
        """Forget a session."""
        with self._registry_lock:
            self._sessions.pop(session_id, None)
            self._locks.pop(session_id, None)

    def clear(self) -> None:
        """Forget every session."""
        with self._registry_lock:
            self._sessions.clear()
            self._locks.clear()

    def session_ids(self) -> list[str]:
        """Every known session id."""
        return list(self._sessions)


#: The application-wide registry.
registry = SessionRegistry()
