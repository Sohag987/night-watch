# Night Watch

**A real-time fraud-rule engine API for banking and MFS events.**

Night Watch processes events within an in-memory night session, applies configurable fraud rules, and returns a decision with the relevant facts and account balance. It is built for the BYTE CITY AI Hackathon Mission 01 API challenge.

**Team:** Ctrl-Z Warriors · **Team reference:** `RCF27-HACK-06P21H`

**Live API:** [night-watch-w83t.onrender.com](https://night-watch-w83t.onrender.com) · [Health check](https://night-watch-w83t.onrender.com/health) · [Interactive API docs](https://night-watch-w83t.onrender.com/docs)

## Features

- `GET` and `HEAD /health` for health monitoring.
- `POST /decide` for session setup and banking-event decisions.
- Strict JSON and field validation with documented error codes.
- Per-session event ordering, out-of-order buffering, duplicate handling, and stale-sequence detection.
- In-memory account ledger with approvals, declines, holds, freezes, internal transfers, and analyst verdicts.
- Dhaka-time transaction facts and 49 history-based `f.*` features.
- Natural-language rule compilation with Gemini and a deterministic offline fallback.
- Single-worker async service to keep in-memory session state consistent.

## Tech Stack

| Area | Technology |
| --- | --- |
| Language | Python 3.11 |
| API | FastAPI, Starlette, Uvicorn |
| HTTP client | HTTPX |
| Configuration | python-dotenv |
| Tests | pytest, pytest-asyncio |
| Runtime rule compiler | Google Gemini API (optional; deterministic fallback is included) |
| Hosting | Render Web Service |
| Database | None; session and ledger state are in memory |

## Project Structure

```text
app/
  main.py                 FastAPI app and HTTP endpoints
  validator.py            Raw JSON and event validation
  sequencer.py             Session ordering, buffering, and idempotency
  bank.py                  Ledger and 7-step decision pipeline
  facts.py                 Built-in facts and historical features
  rule_engine.py           Strictly typed rule evaluation
  rule_compiler.py         Gemini integration, cache, and AST validation
  deterministic_parser.py  Offline English-rule parser
scripts/
  verify_api.py            Local or deployed API smoke test
  test_gemini_live.py      Optional live Gemini check
tests/                     Unit and integration tests
render.yaml                Render service configuration
```

## Prerequisites

- Python 3.11 or newer
- Git
- A Gemini API key only if you want rules compiled through Gemini. The deterministic parser can handle supported rule text without a key.

## Local Setup

From the project root:

```bash
python -m venv .venv
```

Activate the environment:

```powershell
# Windows PowerShell
.\.venv\Scripts\Activate.ps1
```

```bash
# macOS / Linux
source .venv/bin/activate
```

Install dependencies:

```bash
python -m pip install -r requirements.txt
```

## Environment Variables

Copy `.env.example` to `.env` and add a Gemini key if you will use the hosted LLM compiler. Never commit `.env` or paste a key into a request body.

| Variable | Purpose |
| --- | --- |
| `GEMINI_API_KEY` | Primary Gemini API key; optional when using the deterministic parser. |
| `GEMINI_API_KEYS` | Optional comma-separated backup keys. |
| `GEMINI_MODEL` | Primary model; defaults to `gemini-2.5-flash`. |
| `GEMINI_FALLBACK_MODELS` | Models to try after the primary model. |

## Run the API

Run one worker because session state is stored in memory:

```bash
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

Then open:

- Health: <http://127.0.0.1:8000/health>
- Interactive API docs: <http://127.0.0.1:8000/docs>

## API

| Method | Endpoint | Purpose |
| --- | --- | --- |
| GET | `/` | Returns the team name, `Ctrl-Z Warriors`. |
| HEAD | `/` | Returns HTTP 200 for monitors that send HEAD requests to the root URL. |
| GET | `/health` | Returns `{"status":"ok"}`. |
| HEAD | `/health` | Health check for monitors that send HEAD requests. |
| POST | `/decide` | Starts a session or submits an event for a decision. |

### Request flow

1. Send a `SESSION_START` event with `seq: 1`, session configuration, accounts, and rules.
2. Send later events with the same `session_id` and increasing sequence numbers (`2`, `3`, ...).
3. Inspect the HTTP status and JSON response. Money events include the decision and resulting `balance_after`; other event types return `ACK`.

Example health check:

```bash
curl -i http://127.0.0.1:8000/health
```

Example malformed request (expected `400 MALFORMED_JSON`):

```bash
curl -i -X POST http://127.0.0.1:8000/decide \
  -H 'Content-Type: application/json' \
  -d ''
```

Use `/docs` or Postman to send a complete JSON event. The `SESSION_START` configuration and event-specific required fields are validated before state changes.

### Error responses

Errors use a JSON body such as `{"error":"MISSING_FIELD"}`.

| HTTP status | Examples |
| --- | --- |
| 400 | `MALFORMED_JSON`, `MISSING_FIELD`, `INVALID_FIELD`, `UNKNOWN_TYPE`, `UNKNOWN_SESSION`, `UNKNOWN_ACCOUNT` |
| 409 | `PAYLOAD_MISMATCH`, `STALE_SEQ` |
| 422 | `COMPILATION_FAILED` |

## Tests and Verification

Run the automated test suite:

```bash
python -m pytest -v
```

Run the API verifier against a local server:

```bash
python scripts/verify_api.py --base-url http://127.0.0.1:8000
```

The verifier checks `/health`, the included Night 0 sample flow with out-of-order events, validation responses, and concurrent transfers. It does not require the live Gemini API key for the deterministic fallback path.

Optional live Gemini check:

```bash
python scripts/test_gemini_live.py
```

## Deployment on Render

This repository includes `render.yaml`. If Render can access the GitHub repository, create a **Blueprint** from it. For a public repository that does not appear in Render's GitHub list, create **New → Web Service → Public Git Repository** and enter the repository URL. Leave **Root Directory** blank when the project files are at the repository root.

For manual service setup, use:

- Runtime: Python 3
- Build command: `pip install -r requirements.txt`
- Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1`
- Health check path: `/health`
- Environment variable: `PYTHON_VERSION=3.11.11`

Add `GEMINI_API_KEY` in Render's Environment settings if using Gemini. Public Git Repository services need manual deploys after repository changes; a Git-connected service can deploy automatically from its linked branch.

## Demo Video

Add the YouTube or Google Drive demo link here after recording.

## State and Runtime Notes

- Session, ledger, rule cache, and event history are held in memory. A process restart clears active sessions.
- Run a single Uvicorn worker; multiple workers would have separate in-memory state.
- Render's free web services can spin down while idle, so the first request after inactivity may take longer.

## AI Models and Tools

**Runtime AI:** Google Gemini API is used to translate natural-language rules into a validated condition AST. The configured model defaults to `gemini-2.5-flash`, with `gemini-2.5-flash-lite` and `gemini-2.0-flash` as configured fallback models. When Gemini is unavailable or no key is configured, supported rules can use the deterministic parser.

**AI coding assistance:** Google Gemini and Google Antigravity AI Coding Assistant were used during development for planning, implementation assistance, and test authoring. The team reviewed and tested the resulting code.

## Credits

- [FastAPI](https://fastapi.tiangolo.com/), [Starlette](https://www.starlette.io/), and [Uvicorn](https://www.uvicorn.org/) for the API runtime.
- [HTTPX](https://www.python-httpx.org/) for async HTTP requests and API checks.
- [python-dotenv](https://github.com/theskumar/python-dotenv) for local environment configuration.
- [pytest](https://docs.pytest.org/) and [pytest-asyncio](https://pytest-asyncio.readthedocs.io/) for automated tests.
- [Google Gemini API](https://ai.google.dev/) for optional natural-language rule compilation.
