"""Replay the real Night 0 file and compare against the recorded responses.

This test drives the *live* Gemini model: the rules in Night 0 are written in
English and only the model can compile them. It is skipped when no API key is
configured.

The deliveries are replayed in *wave* order, not file order. Night 0 has an
`ooo` wave whose `order` is `[4, 3]`, so seq 4 is delivered before seq 3 and
the sequencer has to hold it back until seq 3 arrives.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

NIGHT_FILE = Path(__file__).parent.parent.parent / "Night_Watch_Night_0.json"

pytestmark = [
    pytest.mark.live_llm,
    pytest.mark.skipif(
        not os.getenv("GEMINI_API_KEY"), reason="GEMINI_API_KEY is not configured"
    ),
]


def _load_night() -> dict:
    """Load the real Night 0 file."""
    return json.loads(NIGHT_FILE.read_text(encoding="utf-8"))


def _delivery_order(night: dict) -> list[dict]:
    """The deliveries in the order they actually arrive.

    A night is delivered in blocks. The `ooo` wave lists the sequence numbers
    it delivers and the order to deliver them in — Night 0's is `[4, 3]`, so
    seq 4 is delivered before seq 3 and the sequencer has to hold it back.
    The wave sits after the plain in-order block, so seq 1 and 2 arrive first.
    """
    by_seq = {d["event"]["seq"]: d for d in night["deliveries"]}
    wave_seqs: set[int] = set()
    for wave in night.get("waves", []):
        wave_seqs.update(wave.get("order", []))

    ordered: list[dict] = []
    seen: set[int] = set()

    # The plain in-order block first.
    for delivery in night["deliveries"]:
        if delivery["event"]["seq"] in wave_seqs:
            continue
        ordered.append(delivery)
        seen.add(delivery["event"]["seq"])

    # Then each wave, in the order the wave names.
    for wave in night.get("waves", []):
        for seq in wave.get("order", []):
            if seq in seen:
                continue
            ordered.append(by_seq[seq])
            seen.add(seq)

    # Anything the waves did not mention.
    for delivery in night["deliveries"]:
        if delivery["event"]["seq"] not in seen:
            ordered.append(delivery)
            seen.add(delivery["event"]["seq"])

    return ordered


@pytest.fixture(autouse=True)
def live_llm(monkeypatch: pytest.MonkeyPatch) -> None:
    """Use the real Gemini client instead of the stub."""
    import app.llm.client as client_module
    import app.rules.compiler as compiler_module

    client_module.reset_client()
    monkeypatch.setattr(client_module, "_client", None)
    monkeypatch.setattr(compiler_module, "get_client", client_module.get_client)


def test_night_0_matches_the_recorded_responses(client: TestClient) -> None:
    """Every delivery in Night 0 produces the recorded response body.

    An event that arrives before its predecessor cannot be decided yet, so
    its first answer is a deferral. The recorded body is what the event
    becomes once the gap fills, and that is checked separately.
    """
    night = _load_night()
    deliveries = _delivery_order(night)
    assert deliveries, "Night 0 has no deliveries"

    for delivery in deliveries:
        event = delivery["event"]
        response = client.post("/decide", json=event)
        assert response.status_code == delivery["status"], f"seq {event['seq']} status"

        body = response.json()
        expected = delivery["body"]

        if body.get("deferred"):
            # Early arrival: held until the missing seq arrives.
            assert body["decision"] == "ACK", f"seq {event['seq']} deferred decision"
            assert body["reason_codes"] == ["DEFERRED"], f"seq {event['seq']} deferred reasons"
            continue

        assert body["seq"] == event["seq"], f"seq {event['seq']} answered for another seq"
        assert body["decision"] == expected["decision"], f"seq {event['seq']} decision"
        assert body["reason_codes"] == expected["reason_codes"], f"seq {event['seq']} reasons"
        assert body["matched_rules"] == expected["matched_rules"], f"seq {event['seq']} rules"
        assert body["actions"] == expected["actions"], f"seq {event['seq']} actions"

        if "balance_after" in expected:
            assert body["balance_after"] == expected["balance_after"], f"seq {event['seq']} balance"
        if "facts" in expected:
            assert body["facts"] == expected["facts"], f"seq {event['seq']} facts"


def test_the_deferred_event_is_decided_once_its_predecessor_arrives(
    client: TestClient,
) -> None:
    """Seq 4 arrives early, waits, and then gets its recorded decision.

    Its recorded body is what it becomes *after* the gap fills, so the
    deferred answer and the final answer are both checked.
    """
    night = _load_night()
    by_seq = {d["event"]["seq"]: d for d in night["deliveries"]}

    for seq in (1, 2):
        response = client.post("/decide", json=by_seq[seq]["event"])
        assert response.status_code == 200, response.text

    early = client.post("/decide", json=by_seq[4]["event"])
    assert early.status_code == 200, early.text
    assert early.json()["deferred"] is True
    assert early.json()["reason_codes"] == ["DEFERRED"]

    # Seq 3 arrives; seq 4 is released with it and gets its recorded answer.
    late = client.post("/decide", json=by_seq[3]["event"])
    assert late.status_code == 200, late.text
    assert late.json()["decision"] == by_seq[3]["body"]["decision"]

    from app.state.registry import registry

    session = registry.get(by_seq[3]["event"]["session_id"])
    assert session is not None
    final = session.responses[4]
    assert final.decision == by_seq[4]["body"]["decision"]
    assert final.reason_codes == by_seq[4]["body"]["reason_codes"]


def test_the_out_of_order_wave_is_delivered_out_of_order(client: TestClient) -> None:
    """Night 0 really does deliver seq 4 before seq 3."""
    night = _load_night()
    order = [d["event"]["seq"] for d in _delivery_order(night)]
    assert order.index(4) < order.index(3), f"expected 4 before 3, got {order}"
