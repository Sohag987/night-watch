# Design decisions

Short notes on why each choice was made.

## The ruleset is compiled by Gemini, not by a hand-written parser

The Rule Language is English. Writing a parser for it means a grammar, a
keyword table, a set of operator phrases, and a long tail of sentences that
break the grammar. The rules in a real night are written by people, in
whatever words suit them, and a night must not fail because a rule used a
phrasing the parser did not know.

So the sentence goes to Gemini, which is given the keyword table and answers
with a JSON condition tree. The model has already read far more English than
any grammar we would write, and it handles the phrasings the problem
statement actually uses — "on top of both of those either ... or ...",
"hold it for the analysts as an account takeover, and keep checking the rest".

The keyword table is the contract. The model may only name a keyword that is
in the table, and the compiler checks every clause against it before the rule
runs. A model that invents a keyword produces a translation failure, not a
rule that silently never fires.

## The model answers with a flat clause list, not a nested tree

The AST is a tree: `all`, `any`, `not`, `comparison`. Gemini's schema
validator will not populate a recursive `children` array — a nested schema
comes back with empty objects inside it. The model therefore answers with a
flat list of clauses, each carrying its `join` (`and` or `or`) and an optional
`negated` flag, and the compiler rebuilds the tree from that. The flat shape
is what the API can express; the tree is what the evaluator wants.

## A ruleset that cannot be compiled does not stop the night

If Gemini is unreachable or answers with nonsense, the session continues with
no rules and every event is approved. A bad rule at 23:00 should not take the
whole night down. The failure is logged; the API reports it as
`LLM_UNAVAILABLE` when the caller asks for the ruleset directly.

## `RULES_UPDATE` shows the model what has already happened

A ruleset can be replaced mid-night, and the new rules are written against
the events already seen. The events so far are passed to the model with the
new sentences, so a rule can be read against what actually happened rather
than against a blank session.

## Flat package layout

The skill fixes the layout as `app/api`, `app/schemas`, `app/ingest`, `app/state`,
`app/pipeline`, `app/rules`, `app/features`. No service/repository layers were
added — the goal is a demo that runs, not a deep architecture. `app/llm` is the
one addition: the Gemini client is a separate concern from the rules, and
keeping it on its own makes it easy to stub in the tests.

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

## A hold is a second state, not a debit

A `HOLD` places the amount against the account's available balance; it does
not move the balance. `balance_after` reports the *available* balance, so a
hold of 15000 on a balance of 80000 leaves 65000 available. Only `APPROVE`
debits.

## Hold capacity counts holds, not Taka

`hold_capacity_per_hour` is the number of transactions an hour that may be
held for the analysts — the analyst queue has a depth, not a budget. A night
that holds six transactions in an hour when the capacity is five cannot hold
the sixth; it is not a question of 50000 Taka.

## The response reports the facts the rules read

`facts` holds the keywords the evaluated rules referred to — not every value
the session could compute. A rule that was evaluated but did not match still
read its facts, so they appear; the raw `event.*` fields do not, because they
are already on the response as `amount` and `account_id`.

## The unit tests stub the LLM

The rule compiler talks to a network API, so the unit tests replace it with a
stub that answers from the rule sentence. The tests then exercise the real
compiler, the real AST and the real evaluator without a network call. The
tests marked `live_llm` cover the model itself and are skipped when no API
key is configured.

## An unknown event type is rejected

The problem statement names fifteen-plus event types. A type the service does
not model is a clear `UNPROCESSABLE_EVENT`, not a generic pass-through: a
silent no-op on an event we do not understand is worse than an error, because
it looks like the night ran fine.
