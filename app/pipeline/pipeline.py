"""The 7-step money decision, in order, returning one response.

Steps (Problem Statement §10.2):

1. Validate the event and normalise its payload.
2. Order it against the session's sequence cursor.
3. Detect duplicates and replay the cached answer.
4. Compute features and built-in facts over the session history.
5. Evaluate the compiled ruleset in priority order.
6. Apply the decision to the ledger (hold, decline or approve).
7. Produce the explanation, reason codes and analyst verdict.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from app.errors import UnprocessableEventError
from app.features.features import compute_features
from app.pipeline.verdicts import derive_verdict
from app.rules.evaluator import Evaluator
from app.schemas.config import SessionStartConfig
from app.schemas.config import RulesetConfig, RuleSpec
from app.schemas.events import ACK_ONLY_TYPES, event_model_for, known_event_type
from app.schemas.response import DecisionResponse
from app.state.session import Session

logger = logging.getLogger(__name__)


def _now() -> datetime:
    """The current UTC time."""
    return datetime.now(timezone.utc)


def _ack_response(session: Session, envelope, payload: dict[str, Any]) -> DecisionResponse:
    """Acknowledge an event that carries no money decision."""
    session.last_seq = max(session.last_seq, envelope.seq)
    session.record_event(envelope.ts, envelope.type, payload)

    from app.ingest.dedup import fingerprint

    response = DecisionResponse(
        session_id=envelope.session_id,
        seq=envelope.seq,
        decision="ACK",
        reason_codes=["NONE"],
        matched_rules=[],
        actions=[],
        facts={},
        explanation=f"{envelope.type} carries no money decision; acknowledged.",
        timestamp=_now(),
    )
    session.payloads[envelope.seq] = fingerprint(envelope.payload or {})
    session.responses[envelope.seq] = response
    return response


def step1_validate(envelope) -> dict[str, Any]:
    """Validate the event payload against its event model."""
    if not known_event_type(envelope.type):
        raise UnprocessableEventError(
            f"Unknown event type {envelope.type!r}"
        )

    model = event_model_for(envelope.type)
    if model is None:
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
        customer=payload.get("customer"),
        rule_texts=rule_texts,
    )


def _facts_used_by(rules, facts: dict[str, Any]) -> dict[str, Any]:
    """The facts the evaluated rules read.

    The response reports what the decision was based on: every keyword a rule
    that was evaluated referred to. A rule that was evaluated but did not
    match still read its facts, so they are reported too.

    Raw `event.*` values are left out — they are the event's own fields and
    are already on the response as `amount` and `account_id`.
    """
    used: dict[str, Any] = {}
    for rule in rules:
        for name in _keywords_in(rule.condition):
            if name.startswith("event."):
                continue
            if name in facts and name not in used:
                used[name] = facts[name]
    return used


def _keywords_in(condition) -> list[str]:
    """Every keyword a condition tree mentions."""
    from app.rules.ast import AllOf, AnyOf, Comparison, Not

    if condition is None:
        return []
    if isinstance(condition, Comparison):
        return [condition.left]
    if isinstance(condition, AllOf):
        names: list[str] = []
        for child in condition.children:
            names.extend(_keywords_in(child))
        return names
    if isinstance(condition, AnyOf):
        names = []
        for child in condition.children:
            names.extend(_keywords_in(child))
        return names
    if isinstance(condition, Not):
        return _keywords_in(condition.child)
    return []


def step5_evaluate_rules(
    session: Session,
    facts: dict[str, Any],
) -> tuple[str, str | None, list[str], list[str], list[str], list]:
    """Evaluate the ruleset in priority order; the first hit wins.

    A rule whose `stop` flag is set ends the search. A rule that says to keep
    checking lets the next rule run, and the most severe decision wins.

    Returns the decision, the matched rule id, the reason codes, the actions
    the rule asked for, every rule that matched, and the rules that were
    evaluated.
    """
    evaluator = Evaluator(facts)
    decision = "APPROVE"
    rule_id: str | None = None
    reason_codes: list[str] = []
    actions: list[str] = []
    matched: list[str] = []
    evaluated: list = []

    for rule in session.rules:
        evaluated.append(rule)
        if not evaluator.evaluate(rule.condition):
            continue

        matched.append(rule.rule_id)
        if rule_id is None:
            rule_id = rule.rule_id
            reason_codes = [rule.then.reason_code or rule.rule_id]
            actions = list(rule.actions)
            decision = rule.then.action
        else:
            # A later rule that keeps checking may raise the severity.
            decision = _most_severe(decision, rule.then.action)
            if rule.then.action == decision:
                actions = list(rule.actions) or actions

        if rule.then.stop:
            break

    return decision, rule_id, reason_codes, actions, matched, evaluated

def _most_severe(current: str, candidate: str) -> str:
    """Pick the more severe of two decisions."""
    rank = {"APPROVE": 0, "HOLD": 1, "DECLINE": 2}
    return candidate if rank.get(candidate, 0) > rank.get(current, 0) else current


def step6_apply(session: Session, envelope, payload: dict[str, Any], decision: str) -> None:
    """Apply the decision to the ledger."""
    account_id = payload.get("account_id")
    amount = float(payload.get("amount") or 0.0)
    if not account_id or amount <= 0:
        return

    if decision == "HOLD":
        session.ledger.hold(account_id, amount, envelope.ts)
    elif decision == "DECLINE":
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
    if decision in ("APPROVE", "ACK"):
        explanation = "No rule matched; the transaction was approved."
        verdict = None
    else:
        verdict = derive_verdict(facts, reason_codes, rule_id)
        explanation = (
            f"{decision} by {rule_id or 'n/a'}"
            + (f" ({reason_codes[0]})" if reason_codes else "")
            + "; facts: "
            + ", ".join(f"{key}={_format_fact(value)}" for key, value in facts.items())
            + "."
        )
    return explanation, verdict.to_payload() if verdict else {}


def _format_fact(value: Any) -> str:
    """Render a fact value the way the recorded explanations do."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _balance_after(session: Session, payload: dict[str, Any]) -> float | None:
    """The account's available balance once this event has been applied.

    A hold places the amount against the account, so the available balance is
    what the customer can still spend.
    """
    account_id = payload.get("account_id")
    if not account_id:
        return None
    account = session.ledger.get(account_id)
    if account is None:
        return None
    return account.available_balance


def run_pipeline(session: Session, envelope) -> DecisionResponse:
    """Run all seven steps and return the decision response."""
    payload = step1_validate(envelope)

    cached = step3_deduplicate(session, envelope)
    if cached is not None:
        return cached

    step2_order(session, envelope)

    if envelope.type in ACK_ONLY_TYPES:
        return _ack_response(session, envelope, payload)

    facts = step4_compute_facts(session, envelope, payload)
    decision, rule_id, reason_codes, actions, matched, evaluated = step5_evaluate_rules(
        session, facts
    )

    # The response reports the facts the evaluated rules read.
    used_facts = _facts_used_by(evaluated, facts)

    step6_apply(session, envelope, payload, decision)
    explanation, verdict = step7_explain(
        session, envelope, payload, used_facts, decision, rule_id, reason_codes
    )

    session.last_seq = max(session.last_seq, envelope.seq)
    session.record_event(envelope.ts, envelope.type, payload)

    response = DecisionResponse(
        session_id=envelope.session_id,
        seq=envelope.seq,
        decision=decision,
        reason_codes=reason_codes,
        matched_rules=matched,
        actions=actions,
        facts=used_facts,
        explanation=explanation,
        rule_id=rule_id,
        amount=payload.get("amount"),
        account_id=payload.get("account_id"),
        balance_after=_balance_after(session, payload),
        timestamp=_now(),
        analyst_verdict=verdict or None,
    )

    from app.ingest.dedup import fingerprint

    session.payloads[envelope.seq] = fingerprint(envelope.payload or {})
    session.responses[envelope.seq] = response
    return response


def start_session(session: Session, envelope) -> DecisionResponse:
    """Handle a SESSION_START event."""
    body = envelope.payload or {}
    raw_config = body.get("config") or body
    raw_rules = _find_raw_rules(raw_config) or _find_raw_rules(body) or {}

    config = SessionStartConfig.model_validate(
        {key: value for key, value in raw_config.items() if key != "rules"}
    )
    rules = compile_rules_from_specs(_ruleset_from(raw_rules), session)
    session.start(config, rules)
    session.last_seq = envelope.seq

    response = DecisionResponse(
        session_id=envelope.session_id,
        seq=envelope.seq,
        decision="ACK",
        reason_codes=["NONE"],
        matched_rules=[],
        actions=[],
        facts={"rules_loaded": len(rules), "accounts": len(config.accounts)},
        explanation=(
            f"Session started with {len(config.accounts)} account(s) "
            f"and {len(rules)} compiled rule(s)."
        ),
        timestamp=_now(),
    )
    session.payloads[envelope.seq] = fingerprint_of(envelope.payload or {})
    session.responses[envelope.seq] = response
    return response


def compile_rules_from_specs(
    specs: RulesetConfig, session: Session | None = None
) -> list:
    """Compile a ruleset through the LLM, falling back to no rules on failure.

    A ruleset that cannot be compiled must not stop the night from running;
    the session continues with no rules and every event is approved. When a
    `session` is given, the events seen so far are shown to the model, so a
    rule written for this night can be read against what actually happened.
    """
    from app.rules.compiler import compile_ruleset

    texts = [
        {
            "id": spec.id,
            "priority": spec.priority,
            "text": spec.when,
            "then": spec.then,
            "reason_code": spec.reason_code,
        }
        for spec in specs.enabled_rules()
    ]
    if not texts:
        return []
    try:
        return compile_ruleset(texts, history=_history_context(session))
    except Exception as exc:
        logger.error("Could not compile the ruleset: %s", exc)
        return []


def _history_context(session: Session | None) -> list[str]:
    """The events seen so far, rendered for the rule compiler's prompt."""
    if session is None:
        return []
    lines: list[str] = []
    for entry in session.history.entries:
        details = [f"type={entry.type}", f"at={entry.ts.isoformat()}"]
        if entry.account_id:
            details.append(f"account={entry.account_id}")
        if entry.customer_id:
            details.append(f"customer={entry.customer_id}")
        if entry.amount:
            details.append(f"amount={entry.amount}")
        if entry.success is not None:
            details.append(f"success={entry.success}")
        if entry.new_number:
            details.append(f"new_number={entry.new_number}")
        lines.append(", ".join(details))
    return lines


def fingerprint_of(payload: dict[str, Any]) -> str:
    """The dedup fingerprint of a payload."""
    from app.ingest.dedup import fingerprint

    return fingerprint(payload)


def _ruleset_from(raw: Any) -> RulesetConfig:
    """Build a `RulesetConfig` from either the flat or the nested rules shape."""
    if isinstance(raw, dict) and isinstance(raw.get("rules"), list):
        specs = raw["rules"]
        default = raw.get("default") or {}
    else:
        specs = raw if isinstance(raw, list) else []
        default = {}

    return RulesetConfig(
        rules=[
            RuleSpec(
                id=spec.get("id", f"rule-{index}"),
                priority=int(spec.get("priority", 100)),
                when=spec.get("text") or spec.get("when") or "",
                then=spec.get("then") or default.get("decision") or "HOLD",
                reason_code=spec.get("reason")
                or default.get("reason")
                or spec.get("reason_code"),
                enabled=bool(spec.get("enabled", True)),
            )
            for index, spec in enumerate(specs)
        ]
    )


def _find_raw_rules(source: Any) -> Any:
    """Find the rules payload inside a config body, in any of its shapes."""
    if not isinstance(source, dict):
        return None
    if isinstance(source.get("rules"), (list, dict)):
        return source["rules"]
    ruleset = source.get("ruleset")
    if isinstance(ruleset, dict) and isinstance(ruleset.get("rules"), list):
        return ruleset["rules"]
    return None


def update_rules(session: Session, envelope) -> DecisionResponse:
    """Handle a RULES_UPDATE event: swap in a new ruleset and carry on.

    The new ruleset is compiled by the LLM. The rules are written against the
    events that have already been seen, so the model is given the session
    history as context.
    """
    body = envelope.payload or {}
    raw_rules = _find_raw_rules(body) or body
    specs = _ruleset_from(raw_rules)

    rules = compile_rules_from_specs(specs, session)
    session.rules = rules
    session.last_seq = envelope.seq

    response = DecisionResponse(
        session_id=envelope.session_id,
        seq=envelope.seq,
        decision="ACK",
        reason_codes=["NONE"],
        matched_rules=[],
        actions=[],
        facts={"rules_loaded": len(rules)},
        explanation=f"Ruleset replaced with {len(rules)} compiled rule(s).",
        timestamp=_now(),
    )
    session.payloads[envelope.seq] = fingerprint_of(envelope.payload or {})
    session.responses[envelope.seq] = response
    return response
