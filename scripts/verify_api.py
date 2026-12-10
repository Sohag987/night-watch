"""Standalone CLI verifier for Night Watch API (localhost or live HTTPS deployment).

Usage:
    python scripts/verify_api.py --base-url http://127.0.0.1:8000
"""

from __future__ import annotations

import argparse
import asyncio
import copy
import json
from pathlib import Path
import random
import statistics
import sys
import time
from typing import Any
import uuid

import httpx

REPO_ROOT = Path(__file__).resolve().parent.parent

R_ATO_02_TEXT = (
    "If all of these hold: (1) the minutes since the customer's latest SIM swap is 30 or less, "
    "(2) the counterparty is new, and (3) the count of outgoing payments from this account in "
    "the 10 minutes before this one is 1 or more, then decline it as account takeover and "
    "freeze the account. Once that matches, don't check any further rules."
)

R_ATO_03_TEXT = (
    "Hold it as account takeover when all of these hold: (1) the minutes since the customer's "
    "latest SIM swap is 30 or less, (2) the counterparty is new, and (3) the count of failed "
    "logins for this customer in the 45 minutes before this event is at least 2. Once that "
    "matches, don't check any further rules."
)


def _embedded_night0_deliveries() -> list[dict[str, Any]]:
    cust = {
        "id": "P-03",
        "segment": "SALARIED",
        "age_band": "26-35",
        "account_age_days": 540,
        "last_active_days": 1,
        "avg_monthly_out": 40000,
        "home_geo": "BD-DHK",
    }
    ack = {
        "status": 200,
        "body": {
            "decision": "ACK",
            "reason_codes": ["NONE"],
            "matched_rules": [],
            "actions": [],
        },
    }
    return [
        {
            "wave": "seq-1",
            "request": {
                "session_id": "night-0-p03",
                "seq": 1,
                "type": "SESSION_START",
                "ts": "2026-05-01T22:00:00+06:00",
                "received_at": "2026-05-01T22:00:00+06:00",
                "config": {
                    "night_start": "2026-05-01T22:00:00+06:00",
                    "night_end": "2026-05-02T06:00:00+06:00",
                    "hold_capacity_per_hour": 5,
                    "gap_timeout_ms": 1500,
                    "accounts": [
                        {
                            "account_id": "ACC-P03",
                            "customer_id": "P-03",
                            "balance": 120000,
                        }
                    ],
                    "rules": {
                        "version": "R-1",
                        "default": {"decision": "APPROVE", "reason": "NONE"},
                        "rules": [
                            {
                                "id": "R-ATO-02",
                                "priority": 10,
                                "enabled": True,
                                "text": R_ATO_02_TEXT,
                            }
                        ],
                    },
                },
            },
            "expected": ack,
        },
        {
            "wave": "seq-2",
            "request": {
                "session_id": "night-0-p03",
                "seq": 2,
                "type": "LOGIN",
                "ts": "2026-05-01T22:35:00+06:00",
                "received_at": "2026-05-01T22:35:01+06:00",
                "customer": cust,
                "device_id": "DEV-ATK-9",
                "geo": "BD-SYL",
                "success": False,
            },
            "expected": ack,
        },
        {
            "wave": "ooo",
            "request": {
                "session_id": "night-0-p03",
                "seq": 4,
                "type": "SIM_SWAP",
                "ts": "2026-05-01T23:00:00+06:00",
                "received_at": "2026-05-01T23:00:01+06:00",
                "customer": cust,
            },
            "expected": ack,
        },
        {
            "wave": "ooo",
            "request": {
                "session_id": "night-0-p03",
                "seq": 3,
                "type": "LOGIN",
                "ts": "2026-05-01T22:40:00+06:00",
                "received_at": "2026-05-01T22:40:02+06:00",
                "customer": cust,
                "device_id": "DEV-ATK-9",
                "geo": "BD-SYL",
                "success": False,
            },
            "expected": ack,
        },
        {
            "wave": "seq-5",
            "request": {
                "session_id": "night-0-p03",
                "seq": 5,
                "type": "RULES_UPDATE",
                "ts": "2026-05-01T23:10:00+06:00",
                "received_at": "2026-05-01T23:10:01+06:00",
                "rules": {
                    "version": "R-2",
                    "default": {"decision": "APPROVE", "reason": "NONE"},
                    "rules": [
                        {
                            "id": "R-ATO-02",
                            "priority": 10,
                            "enabled": True,
                            "text": R_ATO_02_TEXT,
                        },
                        {
                            "id": "R-ATO-03",
                            "priority": 20,
                            "enabled": True,
                            "text": R_ATO_03_TEXT,
                        },
                    ],
                },
            },
            "expected": ack,
        },
        {
            "wave": "seq-6",
            "request": {
                "session_id": "night-0-p03",
                "seq": 6,
                "type": "TRANSFER",
                "ts": "2026-05-01T23:15:00+06:00",
                "received_at": "2026-05-01T23:15:01+06:00",
                "customer": cust,
                "account_id": "ACC-P03",
                "amount": 35000,
                "rail": "NPSB",
                "device_id": "DEV-ATK-9",
                "geo": "BD-SYL",
                "counterparty": {
                    "account_id": "CP-MULE-77",
                    "bank": "DBBL",
                    "name": "Unknown Receiver",
                    "first_seen": None,
                },
            },
            "expected": {
                "status": 200,
                "body": {
                    "decision": "HOLD",
                    "reason_codes": ["ACCOUNT_TAKEOVER"],
                    "matched_rules": ["R-ATO-03"],
                    "actions": [],
                    "balance_after": 85000,
                    "facts": {
                        "f.mins_since_sim_swap": 15,
                        "counterparty.is_new": True,
                        "f.out_count_10m": 0,
                        "f.failed_logins_45m": 2,
                    },
                },
            },
        },
        {
            "wave": "seq-7",
            "request": {
                "session_id": "night-0-p03",
                "seq": 7,
                "type": "ANALYST_VERDICT",
                "ts": "2026-05-01T23:20:00+06:00",
                "received_at": "2026-05-01T23:20:01+06:00",
                "ref_seq": 6,
                "verdict": "FRAUD",
            },
            "expected": ack,
        },
    ]


def _load_night0(run_tag: str) -> list[dict[str, Any]]:
    json_path = REPO_ROOT / "Night_Watch_Night_0.json"
    if json_path.exists():
        raw = json.loads(json_path.read_text(encoding="utf-8"))
        deliveries = raw["deliveries"] if isinstance(raw, dict) and "deliveries" in raw else raw
    else:
        deliveries = _embedded_night0_deliveries()

    # Stamp a unique session_id per verifier invocation so live endpoints can be tested repeatedly
    deliveries = copy.deepcopy(deliveries)
    for d in deliveries:
        req = d.get("request") or d.get("event")
        req["session_id"] = f"{req['session_id']}-{run_tag}"
    return deliveries


async def run_verification(base_url: str) -> bool:
    base = base_url.rstrip("/")
    run_tag = uuid.uuid4().hex[:8]
    failures: list[str] = []

    def record(name: str, ok: bool, detail: str = "") -> None:
        status = "PASS" if ok else "FAIL"
        suffix = f" — {detail}" if detail else ""
        print(f"[{status}] {name}{suffix}")
        if not ok:
            failures.append(f"{name}: {detail}")

    async with httpx.AsyncClient(base_url=base, timeout=15.0) as client:
        # 1. GET /health
        t0 = time.perf_counter()
        try:
            r_health = await client.get("/health")
            dt_ms = (time.perf_counter() - t0) * 1000
            ok = r_health.status_code == 200 and r_health.json() == {"status": "ok"}
            record("GET /health", ok, f"{r_health.status_code} in {dt_ms:.1f}ms")
        except Exception as exc:
            record("GET /health", False, str(exc))
            return False

        # 2. Full Night 0 Replay (with concurrent OOO [4, 3])
        deliveries = _load_night0(run_tag)
        night0_ok = True
        night0_detail = f"{len(deliveries)} deliveries verified"
        t_n0 = time.perf_counter()
        i = 0
        while i < len(deliveries):
            d = deliveries[i]
            req = d.get("request") or d.get("event")
            if d.get("wave") == "ooo":
                group = [d]
                j = i + 1
                while j < len(deliveries) and deliveries[j].get("wave") == "ooo":
                    group.append(deliveries[j])
                    j += 1

                async def _send_ooo(idx: int, payload: dict[str, Any]) -> httpx.Response:
                    if idx > 0:
                        await asyncio.sleep(0.05 * idx)
                    return await client.post("/decide", json=payload)

                resps = await asyncio.gather(
                    *(
                        _send_ooo(k, item.get("request") or item.get("event"))
                        for k, item in enumerate(group)
                    )
                )
                pairs = list(zip(group, resps))
                i = j
            else:
                resp = await client.post("/decide", json=req)
                pairs = [(d, resp)]
                i += 1

            for item, resp in pairs:
                item_req = item.get("request") or item.get("event")
                exp = item["expected"]
                if resp.status_code != exp["status"]:
                    night0_ok = False
                    night0_detail = f"seq={item_req['seq']} HTTP {resp.status_code} != {exp['status']}"
                    break
                body = resp.json()
                for k_field in (
                    "decision",
                    "reason_codes",
                    "matched_rules",
                    "actions",
                    "balance_after",
                    "facts",
                ):
                    if k_field in exp["body"] and body.get(k_field) != exp["body"][k_field]:
                        night0_ok = False
                        night0_detail = (
                            f"seq={item_req['seq']} {k_field}: {body.get(k_field)!r} != {exp['body'][k_field]!r}"
                        )
                        break
            if not night0_ok:
                break

        n0_ms = (time.perf_counter() - t_n0) * 1000
        record("Night 0 E2E Replay (OOO [4, 3])", night0_ok, f"{night0_detail} ({n0_ms:.1f}ms)")

        # 3. Validation Error Smoke Checks
        r_mal = await client.post(
            "/decide",
            content=b"{broken",
            headers={"Content-Type": "application/json"},
        )
        record(
            "400 MALFORMED_JSON",
            r_mal.status_code == 400 and r_mal.json() == {"error": "MALFORMED_JSON"},
            f"{r_mal.status_code} {r_mal.text}",
        )

        r_type = await client.post(
            "/decide",
            json={
                "session_id": f"err-{run_tag}",
                "seq": 1,
                "type": "BOGUS_EVENT",
                "ts": "2026-05-01T22:00:00+06:00",
                "received_at": "2026-05-01T22:00:00+06:00",
            },
        )
        record(
            "400 UNKNOWN_TYPE",
            r_type.status_code == 400 and r_type.json() == {"error": "UNKNOWN_TYPE"},
            f"{r_type.status_code} {r_type.text}",
        )

        r_sess = await client.post(
            "/decide",
            json={
                "session_id": f"unstarted-{run_tag}",
                "seq": 2,
                "type": "SESSION_END",
                "ts": "2026-05-01T22:00:00+06:00",
                "received_at": "2026-05-01T22:00:00+06:00",
            },
        )
        record(
            "400 UNKNOWN_SESSION",
            r_sess.status_code == 400 and r_sess.json() == {"error": "UNKNOWN_SESSION"},
            f"{r_sess.status_code} {r_sess.text}",
        )

        # 4. Rush-Hour 30-Request Concurrency & Latency Check
        rush_sid = f"rush-{run_tag}"
        r_start = await client.post(
            "/decide",
            json={
                "session_id": rush_sid,
                "seq": 1,
                "type": "SESSION_START",
                "ts": "2026-05-01T22:00:00+06:00",
                "received_at": "2026-05-01T22:00:00+06:00",
                "config": {
                    "night_start": "2026-05-01T22:00:00+06:00",
                    "night_end": "2026-05-02T06:00:00+06:00",
                    "hold_capacity_per_hour": 5,
                    "gap_timeout_ms": 1500,
                    "accounts": [
                        {"account_id": "A-RUSH", "customer_id": "C-RUSH", "balance": 10000}
                    ],
                    "rules": {
                        "version": "v-rush",
                        "default": {"decision": "APPROVE", "reason": "NONE"},
                        "rules": [],
                    },
                },
            },
        )
        if r_start.status_code != 200:
            record("Rush-Hour 30x Concurrency", False, f"SESSION_START failed: {r_start.text}")
        else:
            seqs = list(range(2, 32))
            random.Random(7).shuffle(seqs)

            async def _timed_transfer(s: int) -> tuple[float, httpx.Response]:
                ts0 = time.perf_counter()
                resp = await client.post(
                    "/decide",
                    json={
                        "session_id": rush_sid,
                        "seq": s,
                        "type": "TRANSFER",
                        "ts": "2026-05-01T22:05:00+06:00",
                        "received_at": "2026-05-01T22:05:00+06:00",
                        "customer": {
                            "id": "C-RUSH",
                            "segment": "SALARIED",
                            "age_band": "26-35",
                            "account_age_days": 100,
                            "last_active_days": 0,
                            "avg_monthly_out": 20000,
                            "home_geo": "BD-DHK",
                        },
                        "account_id": "A-RUSH",
                        "amount": 1000,
                        "rail": "NPSB",
                        "device_id": "D-1",
                        "geo": "BD-DHK",
                        "counterparty": {
                            "account_id": "EXT-1",
                            "bank": "BRAC",
                            "name": "Payee",
                            "first_seen": "2025-01-01",
                        },
                    },
                )
                return ((time.perf_counter() - ts0) * 1000, resp)

            wall_t0 = time.perf_counter()
            timed_results = await asyncio.gather(*(_timed_transfer(s) for s in seqs))
            wall_ms = (time.perf_counter() - wall_t0) * 1000
            latencies = sorted(lat for lat, _ in timed_results)
            bodies = [r.json() for _, r in timed_results if r.status_code == 200]
            approves = [b for b in bodies if b.get("decision") == "APPROVE"]
            declines = [b for b in bodies if b.get("decision") == "DECLINE"]
            p50 = statistics.median(latencies)
            p95 = latencies[int(len(latencies) * 0.95) - 1]
            rush_ok = len(bodies) == 30 and len(approves) == 10 and len(declines) == 20
            record(
                "Rush-Hour 30x Concurrency",
                rush_ok,
                f"10 APPROVE / 20 INSUFFICIENT_FUNDS | wall={wall_ms:.1f}ms, p50={p50:.1f}ms, p95={p95:.1f}ms, max={latencies[-1]:.1f}ms",
            )

    print("-" * 64)
    if failures:
        print(f"VERIFICATION FAILED ({len(failures)} check(s) failed)")
        return False
    print("ALL VERIFICATION CHECKS PASSED (100%)")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify Night Watch API end-to-end.")
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
        help="Target Night Watch base URL (default: http://127.0.0.1:8000)",
    )
    args = parser.parse_args()
    ok = asyncio.run(run_verification(args.base_url))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
