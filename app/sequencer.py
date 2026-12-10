"""Per-session out-of-order event sequencer, gap timer, and idempotency engine."""

from __future__ import annotations

import asyncio
import copy
import logging
from typing import Any

from app.bank import SessionState, execute_event, make_ack_body
from app.rule_compiler import CompilationError, VALID_DECISIONS, compile_ruleset

logger = logging.getLogger("night_watch.sequencer")


def strict_json_equal(a: Any, b: Any) -> bool:
    """Recursively compare parsed JSON values with exact type matching (1 != True)."""
    if type(a) is not type(b):
        return False
    if type(a) is dict:
        if len(a) != len(b):
            return False
        for k, va in a.items():
            if k not in b or not strict_json_equal(va, b[k]):
                return False
        return True
    if type(a) is list:
        if len(a) != len(b):
            return False
        return all(strict_json_equal(xa, xb) for xa, xb in zip(a, b))
    return a == b


def _extract_fallback_default(raw_rules: dict[str, Any]) -> dict[str, str]:
    raw_default = raw_rules.get("default")
    if (
        type(raw_default) is dict
        and raw_default.get("decision") in VALID_DECISIONS
        and type(raw_default.get("reason")) is str
        and raw_default["reason"]
    ):
        return {
            "decision": raw_default["decision"],
            "reason": raw_default["reason"],
        }
    return {"decision": "APPROVE", "reason": "NONE"}


class NightWatchSequencer:
    """Manages isolated session states, per-session locks, OOO buffers, and gap timers."""

    def __init__(self) -> None:
        self.sessions: dict[str, SessionState] = {}
        self._start_locks: dict[str, asyncio.Lock] = {}

    def clear(self) -> None:
        """Cancel active gap timers and clear all in-memory session state."""
        for session in self.sessions.values():
            if session.gap_timer is not None and not session.gap_timer.done():
                session.gap_timer.cancel()
                session.gap_timer = None
        self.sessions.clear()
        self._start_locks.clear()

    def get_known_sessions(self) -> dict[str, set[str]]:
        """Return mapping of active session_id -> valid account_id set for validation."""
        return {
            sid: set(session.accounts.keys())
            for sid, session in self.sessions.items()
        }

    async def handle_event(self, event: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        """Route a validated event into its session's ordered execution pipeline."""
        if event["type"] == "SESSION_START":
            return await self._handle_session_start(event)

        session_id = event["session_id"]
        session = self.sessions.get(session_id)
        if session is None:
            return (400, {"error": "UNKNOWN_SESSION"})

        seq = event["seq"]
        wait_fut: asyncio.Future[tuple[int, dict[str, Any]]] | None = None

        async with session.lock:
            # 1. Completed check (Idempotency MUST precede Stale check)
            if seq in session.completed:
                prev_payload, prev_status, prev_body = session.completed[seq]
                if strict_json_equal(event, prev_payload):
                    return (prev_status, copy.deepcopy(prev_body))
                return (409, {"error": "PAYLOAD_MISMATCH"})

            # 2. Buffered check (Concurrent duplicate while waiting for earlier seq)
            if seq in session.buffered:
                buf_payload, buf_fut = session.buffered[seq]
                if not strict_json_equal(event, buf_payload):
                    return (409, {"error": "PAYLOAD_MISMATCH"})
                wait_fut = buf_fut

            # 3. Stale sequence check
            elif seq < session.next_expected_seq:
                return (409, {"error": "STALE_SEQ"})

            # 4. Buffer & either drain contiguous sequence or ensure gap timer is active
            else:
                fut: asyncio.Future[tuple[int, dict[str, Any]]] = (
                    asyncio.get_running_loop().create_future()
                )
                stored_event = copy.deepcopy(event)
                session.buffered[seq] = (stored_event, fut)
                wait_fut = fut

                if seq == session.next_expected_seq:
                    if session.gap_timer is not None:
                        session.gap_timer.cancel()
                        session.gap_timer = None
                    await self._drain_contiguous(session)
                    if session.buffered and session.gap_timer is None:
                        self._schedule_gap_timer(session)
                else:
                    if session.gap_timer is None:
                        self._schedule_gap_timer(session)

        assert wait_fut is not None
        res_status, res_body = await wait_fut
        return (res_status, copy.deepcopy(res_body))

    async def _handle_session_start(
        self, event: dict[str, Any]
    ) -> tuple[int, dict[str, Any]]:
        if event["seq"] != 1:
            return (400, {"error": "INVALID_FIELD"})

        session_id = event["session_id"]
        start_lock = self._start_locks.setdefault(session_id, asyncio.Lock())

        async with start_lock:
            if session_id in self.sessions:
                prev_payload, prev_status, prev_body = self.sessions[
                    session_id
                ].completed[1]
                if strict_json_equal(event, prev_payload):
                    return (prev_status, copy.deepcopy(prev_body))
                return (409, {"error": "PAYLOAD_MISMATCH"})

            cfg = event["config"]
            accounts = {
                acc["account_id"]: acc["balance"] for acc in cfg["accounts"]
            }
            session = SessionState(
                session_id=session_id,
                night_start=cfg["night_start"],
                night_end=cfg["night_end"],
                hold_capacity_per_hour=cfg["hold_capacity_per_hour"],
                gap_timeout_ms=cfg["gap_timeout_ms"],
                accounts=accounts,
            )

            raw_rules = cfg["rules"]
            try:
                session.active_ruleset = await compile_ruleset(raw_rules)
                resp: tuple[int, dict[str, Any]] = (200, make_ack_body())
            except CompilationError:
                session.active_ruleset = {
                    "version": raw_rules.get("version", ""),
                    "default": _extract_fallback_default(raw_rules),
                    "rules": [],
                }
                resp = (422, {"error": "COMPILATION_FAILED"})

            stored_event = copy.deepcopy(event)
            session.completed[1] = (stored_event, resp[0], copy.deepcopy(resp[1]))
            session.events_by_seq[1] = stored_event
            session.history.append(stored_event)
            self.sessions[session_id] = session
            return (resp[0], copy.deepcopy(resp[1]))

    async def _drain_contiguous(self, session: SessionState) -> None:
        while session.next_expected_seq in session.buffered:
            cur_seq = session.next_expected_seq
            ev, fut = session.buffered.pop(cur_seq)
            try:
                status, body = await execute_event(session, ev)
            except asyncio.CancelledError:
                if not fut.done():
                    fut.cancel()
                raise
            except Exception as exc:
                logger.exception(
                    "Unexpected error executing seq=%s in session=%s",
                    cur_seq,
                    session.session_id,
                )
                session.next_expected_seq += 1
                if not fut.done():
                    fut.set_exception(exc)
                    fut.exception()
                continue
            session.completed[cur_seq] = (ev, status, copy.deepcopy(body))
            session.events_by_seq[cur_seq] = ev
            session.next_expected_seq += 1
            if not fut.done():
                fut.set_result((status, body))

    def _schedule_gap_timer(self, session: SessionState) -> None:
        expected_seq = session.next_expected_seq
        delay_seconds = session.gap_timeout_ms / 1000.0

        async def _on_gap_timeout() -> None:
            try:
                await asyncio.sleep(delay_seconds)
                async with session.lock:
                    current_task = asyncio.current_task()
                    if session.gap_timer is current_task:
                        session.gap_timer = None
                    if (
                        not session.buffered
                        or session.next_expected_seq != expected_seq
                    ):
                        return
                    session.next_expected_seq = min(session.buffered.keys())
                    await self._drain_contiguous(session)
                    if session.buffered and session.gap_timer is None:
                        self._schedule_gap_timer(session)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception(
                    "Unhandled exception in gap timer for session=%s",
                    session.session_id,
                )

        session.gap_timer = asyncio.create_task(_on_gap_timeout())
