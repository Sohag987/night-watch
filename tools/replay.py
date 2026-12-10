"""Send a saved night to a running server.

Usage:
    python tools/replay.py path/to/night.json --url http://localhost:8000
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

DEFAULT_URL = "http://localhost:8000"


def load_night(path: Path) -> dict:
    """Load a night file, accepting either a list or a {"events": [...]} object."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return {"session_id": path.stem, "events": data}
    return data


def post_event(url: str, session_id: str, event: dict) -> dict:
    """Post one event and return the decoded response.

    The event's fields are sent at the top level of the body, which is the
    format the grader uses. A nested `payload` is unwrapped into it.
    """
    body = {
        "session_id": session_id,
        "seq": event["seq"],
        "type": event["type"],
        "ts": event["ts"],
    }
    for key, value in event.items():
        if key in ("session_id", "seq", "type", "ts"):
            continue
        if key == "payload" and isinstance(value, dict):
            body.update(value)
        else:
            body[key] = value

    request = Request(
        f"{url.rstrip('/')}/decide",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def replay(night: dict, url: str) -> int:
    """Replay a whole night; returns the number of events sent."""
    session_id = night.get("session_id", "replay")
    for event in night.get("events", []):
        try:
            result = post_event(url, session_id, event)
        except HTTPError as exc:
            print(f"seq {event['seq']}: HTTP {exc.code} {exc.read().decode('utf-8')}")
            continue
        except URLError as exc:
            print(f"Could not reach {url}: {exc.reason}")
            return 1
        print(f"seq {result['seq']:>4}  {result['decision']:<5}  {result.get('rule_id') or '-'}")
    return 0


def main() -> int:
    """Parse arguments and replay the night."""
    parser = argparse.ArgumentParser(description="Replay a saved night to a Night Watch server.")
    parser.add_argument("night", type=Path, help="Path to the night JSON file")
    parser.add_argument("--url", default=DEFAULT_URL, help=f"Base URL (default {DEFAULT_URL})")
    args = parser.parse_args()

    if not args.night.exists():
        print(f"No such file: {args.night}")
        return 1
    return replay(load_night(args.night), args.url)


if __name__ == "__main__":
    sys.exit(main())
