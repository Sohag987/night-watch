# Design decisions

Short notes on why each choice was made.

## Flat package layout

The skill fixes the layout as `app/api`, `app/schemas`, `app/ingest`, `app/state`,
`app/pipeline`, `app/rules`, `app/features`. No service/repository layers were
added — the goal is a demo that runs, not a deep architecture.

## State lives in memory, not in a database

A night is short-lived and self-contained: one session holds one night of
activity, then it is thrown away. Keeping state in a `Session` dataclass
behind a registry makes the ordering, hold-capacity and overdraw logic easy to
reason about and to test without a database. `SQLAlchemy` is in
`requirements.txt` for the persistence path but the decision path does not need
it.

## `seq` is the only ordering key

Events carry a per-session `seq`. The sequencer releases them in `seq` order
and buffers anything that arrives early, so a decision never depends on network
arrival order. Timestamps are used for feature windows, never for ordering.

## Duplicates are cached, not recomputed

A repeated `seq` with the same payload returns the stored response, so a
retrying client cannot double-hold or double-debit. A repeated `seq` with a
*different* payload is a conflict and returns 422.

## Missing values fail closed

`neq` and `is_missing` are true when a fact is absent; every other operator is
false. A rule that needs a value the session does not have therefore does not
fire, while "this must not be X" style rules still work. See
`app/rules/evaluator.py`.

## Windows are inclusive at both ends

"Last 30 minutes" includes an event exactly 30 minutes old. The boundary case
is the one that gets tested most often in practice, so it is pinned down in
`tests/unit/test_features.py`.

## The current event is not counted in its own window

History holds only *past* events. The current event is recorded after the
decision, so it can never satisfy a count-based rule about itself.

## Holds are a second state, not a debit

A `HOLD` places an amount against the account's available balance and consumes
hourly hold capacity; it does not move the balance. A `BLOCK` freezes the
account. Only `ALLOW` debits.

## Rule compilation happens once, at session start

English rule sentences are compiled to a priority-ordered list of rules when
the `SESSION_START` event arrives. Compiling per event would make the hot path
needlessly slow and would let a bad rule fail mid-night.

## The translator is deliberately small

The supported grammar covers comparisons, `and`/`or`/`not`, lists and a fixed
set of operator phrases. A larger grammar is not needed for the demo, and a
small grammar is far easier to test. Unrecognised text raises
`RULE_TRANSLATION_FAILED` rather than silently matching nothing.
