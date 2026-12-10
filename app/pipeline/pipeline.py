"""The 7-step money decision, in order, returning one response.

Steps (Problem Statement §10.2):

1. Validate the event and normalise its payload.
2. Order it against the session's sequence cursor.
3. Detect duplicates and replay the cached answer.
4. Compute features and built-in facts over the session history.
5. Evaluate the compiled ruleset in priority order.
6. Apply the decision to the ledger (hold, block or allow).
7. Produce the explanation, reason codes and analyst verdict.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.errors import UnprocessableEventError
from app.features.features import compute_features
from app.pipeline.verdicts import derive_verdict
from app.rules.evaluator import Evaluator
from app.schemas.config import SessionStartConfig
from app.schemas.events import event_model_for
from app.schemas.response import DecisionResponse
from app.state.session import Session


def _now() -> datetime:
    """The current UTC time."""
    return datetime.now(timezone.utc)


def step1_validate(envelope) -> dict[str, Any]:
    """Validate the envelope payload against its event model."""
    model = event_model_for(envelope.type)
    if model is None:
        # Unknown types are accepted but carry no validated payload.
        return dict(envelope.payload or {})

    try:
        validated = model.model_validate(envelope.payload or {})
    except Exception as exc:  # pydantic ValidationError
        raise UnprocessableEventError(
            f"Invalid payload for event type {envelope.type!r}: {exc}"
        ) from exc
    return validated.model_dump()


def step2_order(session: Session, envelope) -> bool:
    """Order the event against the session's sequence cursor.

    Returns True when the event is in order, False when it must wait.
    """
    if not session.started:
        raise UnprocessableEventError(
            "Session has not started; a SESSION_START event must come first"
        )
    return envelope.seq >= session.last_seq + 1


def step3_deduplicate(session: Session, envelope) -> Any | None:
    """Return the cached response when this event is a duplicate."""
    from app.ingest.dedup import fingerprint

    if envelope.seq in session.payloads:
        if session.payloads[envelope.seq] == fingerprint(envelope.payload or {}):
            return session.responses.get(envelope.seq)
        raise UnprocessableEventError(
            f"seq {envelope.seq} was already processed with a different payload"
        )
    return None


def step4_compute_facts(session: Session, envelope, payload: dict[str, Any]) -> dict[str, Any]:
    """Compute every fact the ruleset may reference."""
    account_state = session.account_state(payload.get("account_id"))
    rule_texts = [rule.source_text for rule in session.rules]
    return compute_features(
        moment=envelope.ts,
        payload=payload,
        history=session.history,
        account_state=account_state,
        rule_texts=rule_texts,
    )


def step5_evaluate_rules(session: Session, facts: dict[str, Any]) -> tuple[str, str | None, list[str]]:
    """Evaluate the ruleset in priority order; first hit wins."""
    evaluator = Evaluator(facts)
    for rule in session.rules:
        if evaluator.evaluate(rule.condition):
            reason = rule.then.reason_code or rule.rule_id
            return rule.then.action, rule.rule_id, [reason]
    return "ALLOW", None, []


def step6_apply(session: Session, envelope, payload: dict[str, Any], decision: str) -> None:
    """Apply the decision to the ledger."""
    account_id = payload.get("account_id")
    amount = float(payload.get("amount") or 0.0)
    if not account_id or amount <= 0:
        return

    if decision == "HOLD":
        session.ledger.hold(account_id, amount, envelope.ts)
    elif decision == "BLOCK":
        session.ledger.freeze(account_id)
    else:
        session.ledger.debit(account_id, amount)


def step7_explain(
    session: Session,
    envelope,
    payload: dict[str, Any],
    facts: dict[str, Any],
    decision: str,
    rule_id: str | None,
    reason_codes: list[str],
) -> tuple[str, dict[str, Any]]:
    """Build the explanation text and the analyst verdict payload."""
    if decision == "ALLOW":
        explanation = "No rule matched; the transaction was allowed."
        verdict = None
    else:
        verdict = derive_verdict(facts, reason_codes, rule_id)
        explanation = (
            f"Rule {rule_id or 'n/a'} matched and the transaction was {decision.lower()}ed. "
            f"Analyst verdict: {verdict.verdict}."
        )
    return explanation, verdict.to_payload() if verdict else {}


def run_pipeline(session: Session, envelope) -> DecisionResponse:
    """Run all seven steps and return the decision response."""
    payload = step1_validate(envelope)

    cached = step3_deduplicate(session, envelope)
    if cached is not None:
        return cached

    step2_order(session, envelope)

    facts = step4_compute_facts(session, envelope, payload)
    decision, rule_id, reason_codes = step5_evaluate_rules(session, facts)
    step6_apply(session, envelope, payload, decision)
    explanation, verdict = step7_explain(
        session, envelope, payload, facts, decision, rule_id, reason_codes
    )

    session.last_seq = max(session.last_seq, envelope.seq)
    session.record_event(envelope.ts, envelope.type, payload)

    response = DecisionResponse(
        session_id=envelope.session_id,
        seq=envelope.seq,
        decision=decision,
        reason_codes=reason_codes,
        facts=facts,
        explanation=explanation,
        rule_id=rule_id,
        amount=payload.get("amount"),
        account_id=payload.get("account_id"),
        timestamp=_now(),
        analyst_verdict=verdict or None,
    )

    from app.ingest.dedup import fingerprint

    session.payloads[envelope.seq] = fingerprint(envelope.payload or {})
    session.responses[envelope.seq] = response
    return response


def start_session(session: Session, envelope) -> DecisionResponse:
    """Handle a SESSION_START event."""
    from app.rules.compiler import compile_ruleset

    config = SessionStartConfig.model_validate(envelope.payload or {})
    rules = compile_ruleset(config.ruleset)
    session.start(config, rules)
    session.last_seq = envelope.seq

    response = DecisionResponse(
        session_id=envelope.session_id,
        seq=envelope.seq,
        decision="ALLOW",
        reason_codes=["SESSION_START"],
        facts={"rules_loaded": len(rules), "accounts": len(config.accounts)},
        explanation=f"Session started with {len(config.accounts)} accounts and {len(rules)} rules.",
        timestamp=_now(),
    )
    session.responses[envelope.seq] = response
    return response
