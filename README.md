# Ruhan Hossain 


# Night Watch — Real-Time Fraud-Rule Engine API

**Byte City AI Hackathon — Mission 01**

Night Watch is a deterministic, single-worker asynchronous fraud-decision engine that processes high-concurrency, out-of-order streams of banking and mobile financial service (MFS) events over a night session in Dhaka (`+06:00`), compiles natural-language English fraud policies into strict-typed condition ASTs, and enforces the exact 7-step banking ledger and hold-capacity pipeline.

---

## Architecture Overview

| Module | Responsibility |
| --- | --- |
| `app/main.py` | FastAPI entrypoint exposing `GET /health` and `POST /decide` (manual raw-byte JSON handling with zero FastAPI `422` schema interference). |
| `app/validator.py` | Strict contract validation (`400 MALFORMED_JSON`, `MISSING_FIELD`, `UNKNOWN_TYPE`, `UNKNOWN_SESSION`, `UNKNOWN_ACCOUNT`, `INVALID_FIELD`), enforcing `type(v) is int` / `type(v) is bool` and exact `+06:00` timestamps. |
| `app/sequencer.py` | Per-session `asyncio.Lock` isolation, out-of-order event buffering, configurable `gap_timeout_ms` timers, idempotent replay of completed & buffered duplicates, `409 PAYLOAD_MISMATCH`, and `409 STALE_SEQ`. |
| `app/bank.py` | Isolated `SessionState` ledger and exact 7-step pipeline: money-in credits (even on frozen accounts), frozen-account guard, insufficient-funds guard, rule evaluation, Dhaka-hour hold-capacity degradation (`HOLD_CAPACITY_EXCEEDED`), account freeze actions, internal-transfer settlement, and `ANALYST_VERDICT` escrow release/capture + `confirmed_fraud_payees` tracking. |
| `app/facts.py` | All **8 built-in facts** (`account.balance`, `txn.hour`, `txn.geo_is_home`, `txn.amount_pct_of_monthly_avg`, `counterparty.*`) and all **49 keyword-table historical features** (`f.*`) with exact inclusive `[t - W*60s, t]` `ts` windows, missing-key semantics, and the 6 `include_current=True` aggregations. |
| `app/rule_engine.py` | Strict JSON-typed AST evaluator (`eq`, `neq`, `gt`, `gte`, `lt`, `lte`, `in`, `not_in`, `contains_any` with Unicode NFC + case folding, `is_missing`) and multi-rule severity aggregator (`DECLINE > HOLD > APPROVE`). |
| `app/rule_compiler.py` | Hybrid compiler combining cross-session rule caching, single-flight request deduplication, batched async Gemini REST calls (`thinkingBudget: 0` on `gemini-2.5*`, key/model rotation on `429`/timeouts), strict AST validation (max depth 5), and per-rule offline fallback. |
| `app/deterministic_parser.py` | Complete offline Rule Language §1.7 deterministic English-to-AST parser covering all operators, boolean groupings, explicit type casts, Bangla/Unicode literals, and all 8 built-in + 49 historical keywords (mapping unlisted windows/concepts to `unknown.*`). |

---

## Local Setup & Running

### 1. Create Virtual Environment & Install Dependencies

```bash
python -m venv .venv
# Linux / macOS:
source .venv/bin/activate
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1

pip install -r requirements.txt
```

### 2. Configure Environment Variables

Copy `.env.example` to `.env` and set your Gemini API key (optional for offline tests; used at runtime for LLM rule compilation with automatic deterministic §1.7 fallback):

```bash
cp .env.example .env
```

Supported `.env` variables:
- `GEMINI_API_KEY`: Primary Google Gemini API key.
- `GEMINI_API_KEYS`: Optional comma-separated backup free-tier keys rotated automatically on HTTP `429`.
- `GEMINI_MODEL`: Primary Gemini model (default: `gemini-2.5-flash`).
- `GEMINI_FALLBACK_MODELS`: Comma-separated fallback cascade (default: `gemini-2.5-flash-lite,gemini-2.0-flash`).

### 3. Start the API Server (Single Async Worker)

> **Important:** Always run with `--workers 1` so all in-memory per-session ledgers, out-of-order buffers, and `asyncio.Lock` primitives reside in a single event loop and remain 100% concurrency-safe.

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

---

## Testing & Verification

### Run Full Automated Unit & Integration Test Suite

```bash
pytest -v
```

### Test Live Gemini Free-Tier Rule Compilation

After placing `GEMINI_API_KEY` in `.env`:

```bash
python scripts/test_gemini_live.py
```

### Verify a Running Local or Deployed Endpoint End-to-End

Replays `GET /health`, full Night 0 (`P-03`) with concurrent out-of-order `[4, 3]` wave, `400` validation checks, and a 30-request rush-hour concurrency benchmark:

```bash
python scripts/verify_api.py --base-url http://127.0.0.1:8000
```

---

## Deployment

### Option A — Render (`render.yaml`)

1. Connect the repository/branch in Render (**Blueprint** or **Web Service**).
2. `render.yaml` configures:
   - Build command: `pip install -r requirements.txt`
   - Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1`
   - Health check path: `/health`
3. In the Render dashboard **Environment** tab, set `GEMINI_API_KEY` (and optional `GEMINI_API_KEYS`).
4. Verify the live HTTPS URL:
   ```bash
   python scripts/verify_api.py --base-url https://<your-service>.onrender.com
   ```

### Option B — Docker (`Dockerfile`)

```bash
docker build -t night-watch .
docker run --rm -p 8000:8000 --env-file .env night-watch
```

The production `Dockerfile` uses `python:3.11-slim` and runs `exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1`.

---

## Tech Stack & Open-Source Credits

- **Python 3.11+** (standard library `asyncio`, `dataclasses`, `datetime`, `unicodedata`, `json`, `re`)
- **[FastAPI](https://fastapi.tiangolo.com/)** & **[Starlette](https://www.starlette.io/)** — ASGI web framework
- **[Uvicorn](https://www.uvicorn.org/)** — Lightning-fast ASGI server (`--workers 1`)
- **[HTTPX](https://www.python-httpx.org/)** — Async HTTP client for Gemini REST calls and ASGI/live testing
- **[python-dotenv](https://github.com/theskumar/python-dotenv)** — `.env` configuration loader
- **[Pytest](https://docs.pytest.org/)** & **[pytest-asyncio](https://github.com/pytest-dev/pytest-asyncio)** — Async test suite
- **[Google Gemini API](https://ai.google.dev/)** (`generativelanguage.googleapis.com`) — Runtime natural-language fraud-rule compilation

---

## AI Tools Disclosure (Rulebook §3.1 & §4.1)

In accordance with Byte City AI Hackathon Rulebook §3.1 and §4.1, we disclose the use of the following AI tools and models:

1. **Runtime AI Integration — Google Gemini API (`gemini-2.5-flash`, `gemini-2.5-flash-lite`, `gemini-2.0-flash`):** Used inside `app/rule_compiler.py` via the official Google Generative Language REST API to translate natural-language English fraud policies (`SESSION_START` and `RULES_UPDATE`) into validated Night Watch JSON condition ASTs, paired with strict AST validation and a deterministic offline Rule Language §1.7 fallback parser (`app/deterministic_parser.py`).
2. **Development AI Assistance — Google Gemini & Google Antigravity AI Coding Assistant:** Used during software development for architecture planning, code generation, edge-case auditing, and automated test authoring. All generated logic, ledger mechanics, and specifications were verified against comprehensive unit, concurrency, and Night 0 end-to-end tests.
