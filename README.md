# Night Watch

A rule-driven decision service for a night of transaction events.

Night Watch accepts a stream of events for a session, orders them by `seq`,
computes features over the session history, evaluates a ruleset written in
plain English, and returns a decision — `ALLOW`, `HOLD` or `BLOCK` — with the
reason codes, the facts it read, and an analyst verdict.

## Base URL

The service runs on `http://localhost:8000` by default.

| Endpoint | Method | Purpose |
| --- | --- | --- |
| `/health` | GET | Liveness probe |
| `/decide` | POST | Process one event, return the decision |
| `/docs` | GET | Interactive OpenAPI docs |

## Running it

```bash
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Then open `http://localhost:8000/docs`.

## Running the tests

```bash
pytest -q
```

## Docker

```bash
docker build -t night-watch .
docker run --rm -p 8000:8000 night-watch
```

## A quick demo

Start a session, then send a transaction.

```bash
curl -s http://localhost:8000/decide \
  -H 'Content-Type: application/json' \
  -d '{
    "session_id": "demo",
    "seq": 0,
    "type": "SESSION_START",
    "ts": "2024-03-15T19:00:00+06:00",
    "payload": {
      "accounts": [{"account_id": "a1", "balance": 100000, "monthly_avg_amount": 20000}],
      "ruleset": {"rules": [
        {"id": "large_new_payee", "priority": 10,
         "when": "if amount is greater than 50000 and the payee is new then HOLD"}
      ]}
    }
  }'

curl -s http://localhost:8000/decide \
  -H 'Content-Type: application/json' \
  -d '{
    "session_id": "demo",
    "seq": 1,
    "type": "TRANSFER",
    "ts": "2024-03-15T21:00:00+06:00",
    "payload": {"account_id": "a1", "amount": 75000, "payee_id": "p-new"}
  }'
```

The second call returns `"decision": "HOLD"`, because the amount exceeds
50000 and the payee has not been seen before.

## The request envelope

Every event uses the same wrapper:

```json
{
  "session_id": "demo",
  "seq": 1,
  "type": "TRANSFER",
  "ts": "2024-03-15T21:00:00+06:00",
  "payload": { }
}
```

`seq` orders events within a session. `type` selects the payload model:
`SESSION_START`, `TRANSFER`, `LOGIN`, `CARD`, `PAYOUT`, `MERCHANT`.

## The response

```json
{
  "session_id": "demo",
  "seq": 1,
  "decision": "HOLD",
  "reason_codes": ["large_new_payee"],
  "facts": { "txn.amount": 75000, "counterparty.is_new": true },
  "explanation": "Rule large_new_payee matched and the transaction was holded.",
  "rule_id": "large_new_payee",
  "amount": 75000,
  "account_id": "a1",
  "timestamp": "2024-03-15T15:00:05.123456+00:00",
  "duplicate": false,
  "deferred": false,
  "gap_filled": false,
  "analyst_verdict": { "verdict": "FRAUD", "confidence": 0.75 }
}
```

## Errors

Every error carries a stable `code`.

| Status | Code | When |
| --- | --- | --- |
| 400 | `BAD_REQUEST` | The envelope is malformed |
| 422 | `UNPROCESSABLE_EVENT` | The payload is invalid, or the session has not started |
| 422 | `RULE_TRANSLATION_FAILED` | A rule sentence could not be compiled |

## Tools

```bash
python tools/replay.py tests/golden/fixtures/sample_night.json --url http://localhost:8000
python tools/gen_nights.py --count 5 --events 50 --out nights/
```

## Layout

```text
app/
├── main.py          FastAPI app: routes, startup, error handlers
├── config.py        constants: gap timeout, capacity, Dhaka timezone
├── errors.py        error codes and their exceptions
├── api/             health, decide
├── schemas/         envelope, events, config, response
├── ingest/          sequencer, dedup, gap timer
├── state/           session, registry, ledger
├── pipeline/        the 7-step decision, verdicts, capacity
├── rules/           keywords, ast, translator, compiler, evaluator, operators
└── features/        history, windows, builtin, features
tests/
├── golden/          replay a saved night
├── unit/            translator, evaluator, features, pipeline
├── api/             error codes, duplicates
└── concurrency/     overdraw
tools/               replay.py, gen_nights.py
docs/                DECISIONS.md, translation_table.md
```

## Further reading

- `docs/DECISIONS.md` — why each design choice was made
- `docs/translation_table.md` — the phrases the rule language understands
