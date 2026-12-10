# Night Watch

A rule-driven decision service for a night of transaction events.

Night Watch accepts a stream of events for a session, orders them by `seq`,
computes features over the session history, evaluates a ruleset written in
plain English, and returns a decision — `APPROVE`, `HOLD` or `DECLINE` — with
the reason codes, the facts it read, and an analyst verdict.

**The ruleset is compiled by Gemini.** A rule sentence in plain English is sent
to the model, which answers with a JSON condition tree over a fixed keyword
table. The tree is validated against that table before it runs, so a rule that
names a keyword the engine cannot compute is a translation failure rather than
a silent no-match.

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

The Gemini key is read from the environment:

```bash
GEMINI_API_KEY=your-key-here
```

It may live in a `.env` file at the project root — `app/llm/client.py` loads
it on import. The model is configurable with `GEMINI_MODEL` (default
`gemini-3.5-flash-lite`).

## Running the tests

```bash
pytest -q
```

The unit tests stub the LLM, so they are fast and need no network. The tests
marked `live_llm` call the real Gemini API and are skipped when
`GEMINI_API_KEY` is not set.

```bash
pytest -q -m live_llm      # only the tests that call Gemini
```

## Docker

```bash
docker build -t night-watch .
docker run --rm -p 8000:8000 --env-file .env night-watch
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
    "config": {
      "accounts": [{"account_id": "a1", "balance": 100000, "monthly_avg_amount": 20000}],
      "rules": {"rules": [
        {"id": "large_new_payee", "priority": 10,
         "text": "if the amount is greater than 50000 and the payee is new then HOLD"}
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
    "account_id": "a1",
    "amount": 75000,
    "payee_id": "p-new"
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
  "account_id": "a1",
  "amount": 75000
}
```

`seq` orders events within a session. `type` selects the payload model. The
event fields may sit at the top level of the body, or nested under `payload` —
both are accepted.

### Event types

| Group | Types |
| --- | --- |
| Session | `SESSION_START`, `SESSION_END`, `RULES_UPDATE` |
| Money | `TRANSFER`, `PAYOUT`, `MFS_CASH_OUT`, `ATM_CASH_OUT`, `CARD_PAYMENT`, `BILL_PAYMENT` |
| Identity | `LOGIN`, `SIM_SWAP`, `CARD`, `CARD_ACTIVATION`, `DEVICE_CHANGE`, `BENEFICIARY` |
| Other | `MERCHANT`, `ANALYST_VERDICT` |

An event type the service does not model is rejected with
`UNPROCESSABLE_EVENT` rather than being passed through.

## The rule language

A rule is an English sentence with a priority and an id:

```json
{
  "id": "R-ATO-02",
  "priority": 10,
  "enabled": true,
  "text": "If the customer's SIM was swapped 60 minutes ago or less, and it's a transfer to a payee they have never paid before, and on top of both of those either the amount is 50000 Taka or more or the account has already sent 1 or more outgoing payments in the 10 minutes before this one, then decline it as an account takeover, freeze the account, and don't check any further rules."
}
```

The model compiles that sentence into a condition tree over the keyword table.

### The keyword table

| Keyword | Meaning |
| --- | --- |
| `event.amount`, `event.rail`, `event.geo`, … | Read off the current event |
| `counterparty.is_new` | The payee has never been paid before |
| `device.is_new`, `card.is_new` | The device or card is new to the session |
| `account.frozen`, `account.balance` | The ledger state |
| `customer.avg_monthly_out`, `customer.home_geo`, … | The customer context |
| `txn.hour`, `txn.dow`, `txn.is_weekend` | The Dhaka clock |
| `txn.amount_pct_of_monthly_avg` | Amount against the monthly average |
| `f.mins_since_sim_swap` | Minutes since the latest SIM swap |
| `f.failed_logins_45m` | Failed logins in the last 45 minutes |
| `f.out_count_10m` | Outgoing payments in the last 10 minutes |
| `f.logins_45m`, `f.txn_count_10m` | Other window counts |

The full table lives in `app/rules/keywords.py`; it is what the model is shown
when it compiles a ruleset.

### Updating the ruleset mid-night

A `RULES_UPDATE` event replaces the ruleset. The events already seen in the
session are shown to the model, so rules written for the rest of the night
can be read against what has actually happened.

## The response

```json
{
  "session_id": "demo",
  "seq": 1,
  "decision": "HOLD",
  "reason_codes": ["ACCOUNT_TAKEOVER"],
  "matched_rules": ["R-ATO-03"],
  "actions": [],
  "facts": {
    "f.mins_since_sim_swap": 15,
    "counterparty.is_new": true,
    "f.out_count_10m": 0,
    "f.failed_logins_45m": 2
  },
  "explanation": "HOLD by R-ATO-03 (ACCOUNT_TAKEOVER); facts: ...",
  "rule_id": "R-ATO-03",
  "amount": 15000,
  "account_id": "A-113",
  "balance_after": 65000,
  "timestamp": "2024-03-15T15:00:05.123456+00:00",
  "duplicate": false,
  "deferred": false,
  "gap_filled": false,
  "analyst_verdict": { "verdict": "FRAUD", "confidence": 0.75 }
}
```

`facts` reports the keywords the evaluated rules read, not every value the
session could compute.

## Decisions

| Decision | What it means |
| --- | --- |
| `APPROVE` | The money moves; the balance is debited. |
| `HOLD` | The amount is placed against the account for an analyst; the balance is not debited, but the available balance drops. |
| `DECLINE` | The money does not move. A rule that asks for it freezes the account. |
| `ACK` | The event carried no money decision. |

## Errors

Every error carries a stable `code`.

| Status | Code | When |
| --- | --- | --- |
| 400 | `BAD_REQUEST` | The envelope is malformed |
| 422 | `UNPROCESSABLE_EVENT` | The payload is invalid, the event type is unknown, or the session has not started |
| 422 | `RULE_TRANSLATION_FAILED` | A rule sentence could not be compiled |
| 502 | `LLM_INVALID_RESPONSE` | Gemini answered with something unusable |
| 503 | `LLM_UNAVAILABLE` | Gemini could not be reached |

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
├── rules/           keywords, ast, compiler, evaluator, operators
├── features/        history, windows, builtin, features
└── llm/             the Gemini client
tests/
├── golden/          replay a saved night, replay the real Night 0
├── unit/            compiler, evaluator, features, pipeline
├── api/             error codes, duplicates, event types
└── concurrency/     overdraw
tools/               replay.py, gen_nights.py
docs/                DECISIONS.md, keyword_table.md
```

## Further reading

- `docs/DECISIONS.md` — why each design choice was made
- `docs/keyword_table.md` — every keyword a rule may reference
