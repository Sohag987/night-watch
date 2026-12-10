"""Generate random nights for stress testing.

Usage:
    python tools/gen_nights.py --count 5 --events 50 --out nights/
"""

from __future__ import annotations

import argparse
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

DHAKA = timezone(timedelta(hours=6))

ACCOUNTS = [f"a{index}" for index in range(1, 6)]
PAYEES = [f"p{index}" for index in range(1, 21)]
DEVICES = [f"d{index}" for index in range(1, 6)]
CHANNELS = ["atm", "pos", "mobile", "web"]


def make_rules() -> list[dict]:
    """A small, representative ruleset."""
    return [
        {"id": "large_amount", "priority": 10, "when": "if amount is greater than 50000 then HOLD"},
        {"id": "new_payee", "priority": 20, "when": "if the payee is new then HOLD"},
        {"id": "night_block", "priority": 5, "when": "if txn.hour is greater than 23 then DECLINE"},
    ]


def make_transfer(seq: int, moment: datetime, rng: random.Random) -> dict:
    """One random transfer event."""
    return {
        "seq": seq,
        "type": "TRANSFER",
        "ts": moment.isoformat(),
        "payload": {
            "account_id": rng.choice(ACCOUNTS),
            "amount": rng.choice([500, 2000, 15000, 60000, 120000]),
            "payee_id": rng.choice(PAYEES),
            "device_id": rng.choice(DEVICES),
            "channel": rng.choice(CHANNELS),
            "currency": "BDT",
        },
    }


def make_night(rng: random.Random, event_count: int) -> dict:
    """Build one night: a SESSION_START plus `event_count` transfers."""
    start = datetime(2024, 3, 15, 18, 0, tzinfo=DHAKA)
    events: list[dict] = [
        {
            "seq": 0,
            "type": "SESSION_START",
            "ts": start.isoformat(),
            "payload": {
                "accounts": [
                    {"account_id": account, "balance": rng.choice([50000, 100000, 250000]), "monthly_avg_amount": 20000}
                    for account in ACCOUNTS
                ],
                "ruleset": {"rules": make_rules()},
            },
        }
    ]
    moment = start
    for index in range(1, event_count + 1):
        moment = moment + timedelta(minutes=rng.randint(1, 90))
        events.append(make_transfer(index, moment, rng))
    return {"session_id": f"gen-{rng.randint(1000, 9999)}", "events": events}


def main() -> int:
    """Parse arguments and write the generated nights."""
    parser = argparse.ArgumentParser(description="Generate random nights for stress testing.")
    parser.add_argument("--count", type=int, default=5, help="How many nights to generate")
    parser.add_argument("--events", type=int, default=50, help="Transfers per night")
    parser.add_argument("--seed", type=int, default=None, help="RNG seed for reproducibility")
    parser.add_argument("--out", type=Path, default=Path("nights"), help="Output directory")
    args = parser.parse_args()

    rng = random.Random(args.seed)
    args.out.mkdir(parents=True, exist_ok=True)
    for index in range(args.count):
        night = make_night(rng, args.events)
        path = args.out / f"night_{index:02d}.json"
        path.write_text(json.dumps(night, indent=2), encoding="utf-8")
        print(f"wrote {path} ({len(night['events'])} events)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
