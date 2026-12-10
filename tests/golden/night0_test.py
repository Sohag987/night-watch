"""Replay a saved night and compare every field of the decision."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

FIXTURES = Path(__file__).parent / "fixtures"


def _load(name: str) -> dict:
    """Load a fixture JSON file."""
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_replay_sample_night_matches_expected(client: TestClient) -> None:
    """Every decision in the saved night matches the recorded expectation."""
    night = _load("sample_night.json")
    expected = _load("sample_night_expected.json")
    by_seq = {item["seq"]: item for item in expected["expected"]}

    for event in night["events"]:
        payload = {
            "session_id": night["session_id"],
            "seq": event["seq"],
            "type": event["type"],
            "ts": event["ts"],
            "payload": event["payload"],
        }
        response = client.post("/decide", json=payload)
        assert response.status_code == 200, response.text
        body = response.json()

        want = by_seq[event["seq"]]
        assert body["decision"] == want["decision"], f"seq {event['seq']} decision"
        assert body["rule_id"] == want["rule_id"], f"seq {event['seq']} rule_id"
        assert body["reason_codes"] == want["reason_codes"], f"seq {event['seq']} reason_codes"
        assert body["session_id"] == night["session_id"]
        assert body["seq"] == event["seq"]
        assert body["facts"] is not None
        assert body["explanation"]


def test_replay_is_deterministic(client: TestClient) -> None:
    """Replaying the same night twice gives the same decisions."""
    from app.api.decide import reset_ingest_state

    night = _load("sample_night.json")
    decisions = []
    for _ in range(2):
        from app.state.registry import registry

        registry.clear()
        reset_ingest_state()
        run = []
        for event in night["events"]:
            payload = {
                "session_id": f"{night['session_id']}-run",
                "seq": event["seq"],
                "type": event["type"],
                "ts": event["ts"],
                "payload": event["payload"],
            }
            run.append(client.post("/decide", json=payload).json()["decision"])
        decisions.append(run)
    assert decisions[0] == decisions[1]
