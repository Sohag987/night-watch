---
name: fastapi-hackathon
description: Use when building or changing a FastAPI hackathon backend with SQLAlchemy and Pydantic. Keeps the flat layout (main, database, models, schemas, routers, auth, tests) clean, fast to build, and easy to demo.
---

# FastAPI Hackathon Project

Read `references/project_layout.md` before creating or restructuring files. It has the exact layout and starter code.

## Layout (fixed, do not add layers)

```
night-watch/
├── app/
│   ├── main.py                 # FastAPI app: wires routes, startup, error handlers
│   ├── config.py               # constants: gap_timeout_ms, timeouts, Dhaka tz
│   │
│   ├── api/
│   │   ├── health.py           # GET /health
│   │   └── decide.py           # POST /decide: parse envelope, dispatch by type
│   │
│   ├── schemas/                # Pydantic models for the request/response contract
│   │   ├── envelope.py         # session_id, seq, type, ts, received_at
│   │   ├── events.py           # one model per event type (TRANSFER, LOGIN, ...)
│   │   ├── config.py           # SESSION_START config, accounts, ruleset
│   │   └── response.py         # decision, reason_codes, facts, explanation, ...
│   │
│   ├── errors.py               # 400/409/422 error codes and their exceptions
│   │
│   ├── ingest/                 # ordering, duplicates, gaps
│   │   ├── sequencer.py        # holds out-of-order events, releases in seq order
│   │   ├── dedup.py            # same seq + same payload -> cached response
│   │   └── gap_timer.py        # gives up on lost seq after gap_timeout_ms
│   │
│   ├── state/                  # per-session in-memory state (one night)
│   │   ├── session.py          # Session: config, accounts, rules, history, seq cursor
│   │   ├── registry.py         # session_id -> Session, plus per-session lock
│   │   └── ledger.py           # balances, holds, freezes, capacity per Dhaka hour
│   │
│   ├── pipeline/               # the money decision, Problem Statement §10.2
│   │   ├── pipeline.py         # the 7 steps, in order, returns one response
│   │   ├── verdicts.py         # ANALYST_VERDICT: FRAUD/LEGIT on holds
│   │   └── capacity.py         # hold capacity per Dhaka hour
│   │
│   ├── rules/                  # Rule Language
│   │   ├── keywords.py         # the keyword table as code (every fact and feature)
│   │   ├── ast.py              # condition / then / stop dataclasses
│   │   ├── translator.py       # English text -> compiled rule (the hard part)
│   │   ├── compiler.py         # ruleset -> list of compiled rules, sorted by priority
│   │   ├── evaluator.py        # all/any/not, operators, missing-value semantics
│   │   └── operators.py        # eq, neq, gt, in, contains_any, is_missing, ...
│   │
│   └── features/               # features and built-in facts over history
│       ├── history.py          # indexes past events by account, card, device, payee
│       ├── windows.py          # "last N minutes, both ends inclusive" helper
│       ├── builtin.py          # txn.hour, counterparty.is_new, txn.amount_pct_of_monthly_avg
│       └── features.py         # one function per f.* keyword, driven by the table
│
├── tests/
│   ├── golden/
│   │   ├── night0_test.py      # replays Night_Watch_Night_0.json, compares every field
│   │   └── fixtures/           # your own handmade nights with expected outputs
│   ├── unit/
│   │   ├── test_translator.py  # English sentence -> expected compiled rule
│   │   ├── test_evaluator.py   # missing values, empty lists, not, neq
│   │   ├── test_features.py    # window edges, key matching, "current event counts?"
│   │   └── test_pipeline.py    # each of the 7 steps, plus HOLD capacity
│   ├── api/
│   │   ├── test_errors.py      # 400/409/422 codes, invalid events change no state
│   │   └── test_duplicates.py  # same seq returns the first answer
│   └── concurrency/
│       └── test_overdraw.py    # many transfers on one account never overdraw
│
├── tools/
│   ├── replay.py               # sends a saved night to your local server
│   └── gen_nights.py           # generates random nights for stress testing
│
├── docs/
│   ├── DECISIONS.md            # short notes: why each design choice was made
│   └── translation_table.md    # phrases you map to keywords, with examples
│
├── Dockerfile
├── requirements.txt            # pinned versions
├── README.md                   # base URL, how to run tests, deploy steps
└── .gitignore
```

Do not create services, repositories, or extra folders unless the user asks. The hackathon goal is a working, clean demo, not a deep architecture.

## Where code goes

- `main.py`: create the FastAPI app, include routers, create tables on startup. No business logic.
- `database.py`: the only place that creates the engine and sessions. Read `DATABASE_URL` from the environment with a SQLite default.
- `models.py`: all tables in one file. Use `Mapped[...]` and `mapped_column(...)`.
- `schemas.py`: all Pydantic models. Separate `Create`, `Update`, and `Read` models. Never return an ORM object without a `response_model`.
- `routers/*.py`: one router per resource. Each router sets its own `prefix` and `tags`.
- `auth.py`: only when the user asks for login or protected routes.
- `tests/`: pytest with `TestClient`. Override `get_db` to use an in-memory SQLite database.

## Coding rules

- Use sync SQLAlchemy (`Session`, `def` routes) unless the user asks for async. It is simpler to debug during a hackathon.
- Routes must always set `response_model` and an explicit status code for POST (`201`) and DELETE (`204`).
- Use `Depends(get_db)` in every route that touches the database. Never open a session at module level.
- Return 404 with a clear message when a record is missing. Check foreign keys (for example, `category_id`) before inserting an item, and return 404 if the category does not exist.
- Use `model_dump(exclude_unset=True)` for PATCH updates.
- Read config from environment variables. Never hardcode secrets or database URLs.
- Type-hint every function. Keep functions under about 25 lines. Move repeated query logic into small helper functions inside the router file.
- Use `ruff` for formatting and linting.

## Demo readiness

Before finishing any change:
1. Run `uvicorn app.main:app --reload` and confirm it starts.
2. Check that `/docs` lists every endpoint.
3. Run `pytest` and confirm it passes.
4. Confirm that a clean `docker build` works with the Dockerfile.
5. Keep sample data in the README or `/docs` so the demo can be shown quickly.

## When the user asks for auth

Add `auth.py` with `OAuth2PasswordBearer`, password hashing with `passlib` or `pwdlib`, and JWT encode and decode with `PyJWT`. Put a `get_current_user` dependency in `auth.py` and use it in protected routers. Do not add auth unless it is requested.